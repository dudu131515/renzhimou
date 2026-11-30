from pathlib import Path
from unittest import TestCase

from adc.reporting.assistant_knowledge import retrieve


ROOT = Path(__file__).resolve().parents[2]


class AssistantKnowledgeTests(TestCase):
    def test_different_business_questions_retrieve_different_requirements(self):
        scenarios = (
            ("一般取消会退预约金吗？", "FR-208", "满 2 小时且不足 24 小时退半"),
            ("爽约预约金不退吗？", "FR-209", "系统不得自动登记爽约"),
            ("预约取消满2小时退多少预约金？", "FR-208", "满 2 小时且不足 24 小时退半"),
            ("实际接诊开始后预约金怎么办？", "FR-304", "预约金全额原路退还义务"),
            ("同店同季度的共同费用怎么按实际接诊分钟比例分摊？", "FR-703", "尾差和零分钟的全部费用留未分配"),
            ("患者主动取消率与实际就诊率分别怎么算？", "FR-603", "同一分母"),
            ("当前预约取消率用的是什么分母？", "FR-603", "同一分母"),
        )
        for question, expected_id, expected_fact in scenarios:
            with self.subTest(question=question):
                result = retrieve(question, limit=1)
                self.assertEqual([item["id"] for item in result], [expected_id])
                self.assertIn(expected_fact, result[0]["summary"])

    def test_confirmed_decision_cites_its_original_source_line(self):
        decision, = retrieve("R06", limit=1)
        self.assertEqual(decision["id"], "R06")
        self.assertIn("同一诊疗退款义务原路重试", decision["summary"])
        self.assertIn("V1.2", decision["version"])
        relative_path, line = decision["reference"].split("#L")
        self.assertEqual(relative_path, "usecase/ADC_开发基线_业务决策与验收记录.md")
        source_line = (ROOT / relative_path).read_text(encoding="utf-8").splitlines()[int(line) - 1]
        self.assertIn(decision["summary"], source_line)

    def test_original_case_is_distinct_from_current_operational_rules(self):
        background, = retrieve("ADC 在广东有多少家诊所，预计未来三年的连锁扩张目标是什么？", limit=1)
        self.assertEqual(background["id"], "case-network")
        self.assertIn("15家诊所", background["summary"])
        self.assertIn("上下文基线(1).docx#p", background["reference"])
        self.assertIn("案例背景", background["version"])

    def test_operator_guide_retrieval_returns_steps_without_demo_identities(self):
        guide, = retrieve("预约日历在哪里比较各牙医的候选空档？", limit=1)
        self.assertTrue(guide["id"].startswith("guide-"))
        self.assertIn("在「预约日历」选择门店和日期", guide["summary"])
        self.assertTrue(guide["reference"].startswith("使用说明.md#L"))
        self.assertNotRegex(guide["summary"], r"demo[.-]|ADC-preview|陈晓雨|许言|林明远|周宁")

    def test_performance_navigation_retrieves_operation_steps(self):
        guide, = retrieve("哪里能选择季度绩效版本？", limit=1)
        self.assertEqual(guide["id"], "guide-performance")
        self.assertIn("从「经营与配置 → 绩效管理」选期间和版本", guide["summary"])

    def test_resource_utilization_retrieves_report_metric_definition(self):
        metric, = retrieve("资源利用率怎么算，预约占用时段怎么计入？", limit=1)
        self.assertEqual(metric["id"], "metric-utilization")
        self.assertIn("未取消正式预约的占用时段计为使用", metric["summary"])

    def test_empty_and_unrelated_queries_return_no_evidence(self):
        for question in ("", "？？", "怎么查询规则？", "火星天气和海拔测量", "请计算库存", "合成甲店 2031-06-04"):
            with self.subTest(question=question):
                self.assertEqual(retrieve(question), [])

    def test_limit_bounds_results_without_mutating_cached_facts(self):
        query = "预约金支付退款、诊疗退款和收款"
        first = retrieve(query, limit=1)
        self.assertEqual(len(first), 1)
        self.assertEqual(retrieve(query, limit=0), [])
        first[0]["summary"] = "invalid cached value"
        results = retrieve(query, limit=999)
        self.assertGreater(len(results), 1)
        self.assertLessEqual(len(results), 6)
        self.assertNotEqual(results[0]["summary"], first[0]["summary"])
        self.assertEqual(set(results[0]), {"id", "title", "summary", "reference", "version"})
