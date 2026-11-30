from io import BytesIO
import json
from time import monotonic
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from adc.common.http import ApiProblem


class AdvisorToolTests(SimpleTestCase):
    def test_stream_accepts_normal_token_overhead_on_long_answers(self):
        from adc.reporting.assistant_provider import stream_completion

        event = {"id": "long-answer", "choices": [{"delta": {"content": "合成说明"}, "finish_reason": None}],
                 "system_fingerprint": "fixture-" * 20}
        line = b"data: " + json.dumps(event).encode() + b"\n\n"
        response = BytesIO(line * 1500 + b"data: [DONE]\n\n")
        with patch("adc.reporting.assistant_provider.open_completion", return_value=response):
            self.assertEqual(len(list(stream_completion([], [], "none", monotonic() + 5))), 1500)

    def test_a_stream_batch_checks_scope_before_broadcast(self):
        from adc.reporting.advisor_agent import collect_round

        def expired_permission():
            raise ApiProblem(403, "DENIED", "权限变化")

        stream = [{"choices": [{"delta": {"content": "仅授权可见的汇总。" * 40}, "finish_reason": "stop"}]}]
        with self.assertRaises(ApiProblem):
            next(collect_round(stream, expired_permission))

    def test_scenario_with_prior_report_needs_a_new_calculation(self):
        from adc.reporting.advisor_agent import missing_business_evidence

        tools = SimpleNamespace(operations={}, booking={}, reports=SimpleNamespace(periods=[]), suggestions=[], evidence={})
        history = [{"role": "assistant", "content": "当时的报表范围:上个月。"}]
        self.assertTrue(missing_business_evidence("情景测算:模拟利润为 128.50 元。", tools, history))
        self.assertTrue(missing_business_evidence("该期间没有可用经营数据。", tools, history))
        self.assertFalse(missing_business_evidence("可以先对比耗材利用和服务满意度。", tools, history))
        self.assertFalse(missing_business_evidence("举例:给某项目试算 500 元的采购节省。", tools, []))

    def test_dentist_workload_evidence_can_show_decimal_hours(self):
        from adc.reporting.advisor_agent import missing_business_evidence

        tools = SimpleNamespace(operations={}, booking={1: "中心口腔门诊"}, reports=SimpleNamespace(periods=[]),
                                suggestions=[], evidence={"summary-1": {"workload": {"total_hours": "7.50"}}})
        self.assertFalse(missing_business_evidence("中心口腔门诊本周累计 7.50 小时。[summary-1]", tools, []))

    def test_material_cost_scenario_keeps_other_factors_unchanged(self):
        from adc.reporting.advisor_tools import cost_scenario

        period = {
            "source_id": "report-1",
            "operations": {"revenue": "1000.00", "material_cost": "300.00", "operating_cost": "100.00", "net_profit": "600.00"},
        }
        result = cost_scenario(period, "material_cost", -10)
        self.assertEqual(result["simulated_profit"], "630.00")
        self.assertEqual(result["profit_difference"], "30.00")
        self.assertEqual(result["simulated_cost"], "270.00")
        self.assertEqual(result["baseline_report"], "report-1")

    def test_disallowed_scenario_does_not_produce_negative_cost(self):
        from adc.reporting.advisor_tools import cost_scenario

        with self.assertRaises(ApiProblem):
            cost_scenario({}, "material_cost", -101)
