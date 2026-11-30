from datetime import datetime
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import caches
from django.contrib.auth.hashers import make_password
from django.test import SimpleTestCase, TestCase

from adc.reporting.assistant_agent import evidence_numbers, numeric_literals, read_turn
from adc.reporting.assistant_provider import InvalidModel
from tests.contract import test_operations_assistant as fixtures
from tests.contract.test_operations_assistant import (
    TRANSPORT, model_message, model_settings, tool_call,
)
from tests.fixtures.scenarios import load_synthetic_base


class AgentEvidenceTests(SimpleTestCase):
    def test_report_decimal_is_available_as_numeric_evidence(self):
        self.assertIn(Decimal("780"), evidence_numbers({"numerator": Decimal("780")}))

    def test_dates_written_with_spaces_do_not_count_as_operating_numbers(self):
        self.assertEqual(numeric_literals("10 月有 6 次就诊，11 月截至 29 日。"), {Decimal(6)})

    def test_cross_store_workload_sums_one_dentists_records(self):
        from adc.reporting.assistant_tools import combined_dentist_workload

        rows = [{"dentist_id": "1", "dentist_name": "林医生", "minutes": "360.00", "visits": visits}
                for visits in (12, 13)]
        self.assertEqual(combined_dentist_workload(rows), [
            {"dentist_name": "林医生", "minutes": "720.00", "hours": "12.00", "visits": 25},
        ])

    def test_policy_answer_can_repeat_the_users_duration_without_authorizing_a_money_claim(self):
        reports = SimpleNamespace(periods=[], sources={}, evidence={})
        sources = {"FR-208": {"summary": "满 2 小时且不足 24 小时退半。"}}
        question = "我提前十小时取消，可以退吗？"
        message = {"content": json.dumps({"answer": "提前 10 小时取消适用退半档。", "source_ids": ["FR-208"]})}
        answer, _ = read_turn(message, sources, reports, question)
        self.assertIn("10 小时", answer)
        message["content"] = json.dumps({"answer": "提前 10 小时取消可以退 10 元。", "source_ids": ["FR-208"]})
        with self.assertRaises(InvalidModel):
            read_turn(message, sources, reports, question)

    def test_multi_store_profit_tool_exposes_the_amount_difference(self):
        from adc.reporting.assistant_tools import clinic_difference

        first = {"clinic_name": "中心", "revenue": "1000.00", "material_cost": "300.00",
                 "operating_cost": "100.00", "net_profit": "600.00"}
        second = {"clinic_name": "滨江", "revenue": "950.00", "material_cost": "350.00",
                  "operating_cost": "90.00", "net_profit": "510.00"}
        difference = clinic_difference(first, second)
        self.assertEqual((difference["from_clinic"], difference["minus_clinic"], difference["net_profit"]),
                         ("中心", "滨江", "90.00"))


class AssistantAgentTests(TestCase):
    databases = {"default", "runtime"}
    login = fixtures.OperationsAssistantTests.login
    analyze = fixtures.OperationsAssistantTests.analyze

    @classmethod
    def setUpTestData(cls):
        load_synthetic_base()
        cls.password = make_password("synthetic-assistant-password")

    def setUp(self):
        caches["report_snapshots"].clear()

    def test_open_question_uses_model_prose_and_recoverable_report(self):
        question = "如果支出吃掉了利润，能按门店说一下主要差异吗？"
        with model_settings(), patch(TRANSPORT, side_effect=[
            model_message(tool_calls=[tool_call("profit_breakdown", {})]),
            model_message(content={"answer": "两店的汇总可以对比，现有记录不足以证明利润变动的原因。", "source_ids": ["report-1"]}),
        ]) as remote:
            client = self.login()
            result = self.analyze(client, {"question": question})
        self.assertEqual(result.status_code, 200, result.content)
        data = result.json()["data"]
        self.assertEqual(data["mode"], "agent")
        self.assertIn("不足以证明", data["answer"])
        self.assertIn(question, remote.call_args_list[0].args[0].data.decode())
        self.assertTrue(data["periods"][0]["reference"])
        self.assertEqual(data["periods"][0]["scope"]["clinic_ids"], ["1", "2"])

    def test_follow_up_keeps_prior_prose_and_can_change_period(self):
        cutoff = datetime.fromisoformat("2031-06-04T22:00:00+08:00")
        date_args = {"date_from": "2031-05-01", "date_to": "2031-05-31"}
        seen = []

        def completion(messages, tools, choice, deadline, **options):
            seen.append(messages.copy())
            sequence = len(seen)
            if sequence in (1, 3):
                call = tool_call("operating_metrics", date_args if sequence == 3 else {})
                return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]},
                                      "finish_reason": "tool_calls"}]}
            return {"choices": [{"message": {"role": "assistant", "content":
                '{"answer":"目前口径对应这两家门店。","source_ids":["report-1"]}'}, "finish_reason": "stop"}]}

        client = self.login()
        with (
            model_settings(),
            patch("adc.reporting.assistant_agent.read_completion", side_effect=completion),
            patch("adc.reporting.assistant_agent.now", return_value=cutoff),
        ):
            first = self.analyze(client, {"question": "请看本期经营概况。"}).json()["data"]
            response = self.analyze(client, {"question": "那换成上个月呢？", "previous_analysis_id": first["analysis_id"]})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("目前口径对应这两家门店", str(seen[2]))
        self.assertEqual(response.json()["data"]["periods"][0]["date_from"], "2031-05-01")

    def test_unauthorized_selected_store_is_rejected_before_remote_call(self):
        client = self.login("demo.front-a")
        with model_settings(), patch(TRANSPORT) as remote:
            response = self.analyze(client, {"question": "我要看各门店本月亏损。"})
        self.assertEqual(response.status_code, 403)
        remote.assert_not_called()

    def test_unsubstantiated_model_amount_is_not_shown(self):
        for evidence in ([], ["report-1"]):
            replies = [model_message(content={"answer": "这两家本月共盈利 7654321.99 元。", "source_ids": evidence})
                       for _ in range(2)]
            if evidence:
                replies.insert(0, model_message(tool_calls=[tool_call("profit_breakdown", {})]))
            with self.subTest(evidence=evidence), model_settings(), patch(TRANSPORT, side_effect=replies):
                result = self.analyze(self.login(), {"question": "麻烦看看两家本月合并利润。"})
                self.assertEqual(result.status_code, 200, result.content)
                self.assertEqual(result.json()["data"]["mode"], "degraded")
                self.assertNotContains(result, "7654321.99")

    def test_answer_can_be_revised_without_unsupported_calculations(self):
        with model_settings(), patch(TRANSPORT, side_effect=[
            model_message(tool_calls=[tool_call("profit_breakdown", {})]),
            model_message(content={"answer": "本期净利润率上升了 7654321.99 个百分点。", "source_ids": ["report-1"]}),
            model_message(content={"answer": "本期报表支持对比门店表现。需要补充同期数据才能判断是否上升。", "source_ids": ["report-1"]}),
        ]) as remote:
            response = self.analyze(self.login(), {"question": "本期利润表能说明什么？"})
        self.assertEqual(response.json()["data"]["mode"], "agent")
        self.assertContains(response, "需要补充同期数据")
        self.assertNotContains(response, "7654321.99")
        self.assertEqual(remote.call_count, 3)

    def test_agent_may_request_clarification_without_a_report(self):
        with model_settings(), patch(TRANSPORT, return_value=model_message(content={
            "answer": "想看哪家门店？要按应计还是实收口径比较？", "source_ids": [],
        })):
            result = self.analyze(self.login(), {"question": "那个数字怎么看？"})
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["data"]["mode"], "agent")

    def test_agent_tool_refuses_unapproved_store_even_if_the_model_requests_it(self):
        client = self.login()
        from adc.identity.models import EmployeeRole
        EmployeeRole.objects.filter(employee_id=8, role__role_code="HQ_OPERATIONS_QUERY").update(scope_clinic_id=1)
        with model_settings(), patch(TRANSPORT, return_value=model_message(tool_calls=[
            tool_call("operating_metrics", {"clinic_ids": ["2"]}),
        ])) as model:
            result = self.analyze(client, {"question": "这段时间哪家门店可能需要关注？", "clinic_ids": [1]})
        self.assertEqual(result.status_code, 403, result.content)
        self.assertEqual(model.call_count, 1)
