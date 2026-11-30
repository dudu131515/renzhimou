from datetime import date, timedelta

from adc.common.http import ApiProblem


METRICS = {
    "attendance_rate": "实际就诊率",
    "unprocessed": "到期未处置",
    "net_received": "诊疗净实收",
    "revenue": "营业收入",
    "material_cost": "诊疗成本",
    "operating_cost": "经营费用",
    "net_profit": "净利润",
    "visits": "就诊数量",
    "workload": "牙医工作量",
    "chair_utilization": "诊椅利用率",
    "business_change": "收入与成本变化",
    "deposit_refund": "预约金退还规则",
    "report_rules": "预约统计口径",
}
POLICY_TOPICS = {"deposit_refund", "report_rules"}
MONEY_METRICS = {"revenue", "material_cost", "operating_cost", "net_profit"}
BUSINESS_METRICS = {*MONEY_METRICS, "visits", "workload", "chair_utilization", "business_change"}
POLICY_VERSION = "ADC 系统规约 · 2026-11-25"
POLICIES = {
    "FR-602": ("正式预约的归期和共享分母", "按最终时段的本地日期归期，已到期的接诊、患者取消、已核实爽约及未处置预约共用分母。诊所取消另列。"),
    "FR-603": ("实际就诊率和缺项", "实际接诊数除以共用分母。分母为零时显示不适用，资料缺失时单独标注。"),
    "FR-604": ("授权经营指标及回查", "授权范围内可核对实收、退款、净实收与来源明细。"),
    "FR-405": ("诊疗资金核算", "净实收为成功收款减成功退款。在途及失败流水不参与净实收，预约金另行核算。"),
    "FR-208": ("预约金取消与退还", "符合普通取消条件时，距离开诊满 24 小时全退，满 2 小时且不足 24 小时退半，不足 2 小时留存。已签到或到开始时点请门店核实。"),
    "FR-207": ("诊所原因取消", "诊所原因无法履约时先协商，无法安排时取消并全额原路退还。"),
    "FR-304": ("实际接诊退金", "实际开始接诊时登记全额原路退还义务，即使退金失败仍保留已接诊事实。"),
    "FR-210": ("退金回执", "匹配的成功回执才记为已退，失败时可以按原业务标识与支付路径重试。"),
}
SOURCES_BY_METRIC = {
    "attendance_rate": ("FR-602", "FR-603"), "unprocessed": ("FR-602", "FR-603"),
    "net_received": ("FR-405", "FR-604"), "report_rules": ("FR-602", "FR-603"),
    "deposit_refund": ("FR-208", "FR-207", "FR-304", "FR-210"),
    **{metric: ("FR-604", "FR-405") for metric in MONEY_METRICS},
    "visits": ("FR-602", "FR-604"), "workload": ("FR-604", "FR-405"),
    "chair_utilization": ("FR-604",), "business_change": ("FR-604", "FR-405"),
}
MAX_DAYS = 366


def periods_valid(first, last):
    if not first <= last < date.max or (last - first).days >= MAX_DAYS:
        raise ApiProblem(400, "VALIDATION_ERROR", "请选择有效期间，每个期间最多 366 天。")


def week_windows(today):
    current_start = today - timedelta(days=today.weekday())
    return {
        "date_from": current_start, "date_to": today,
        "comparison_date_from": current_start - timedelta(days=7),
        "comparison_date_to": today - timedelta(days=7),
    }


def previous_window(first, last):
    return {
        "comparison_date_from": first - timedelta(days=(last - first).days + 1),
        "comparison_date_to": first - timedelta(days=1),
    }


def selection_data(fields):
    return {key: value.isoformat() if isinstance(value, date) else list(map(str, value)) if key.endswith("_ids") else value
            for key, value in fields.items()}
