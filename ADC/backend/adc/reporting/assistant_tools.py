from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from adc.common.http import ApiProblem
from adc.reporting.assistant_intent import periods_valid
from adc.reporting.assistant_service import approved_metrics, fresh_scope, report_reference
from adc.reporting.fact_queries import consistent_read
from adc.reporting.operations_service import APPOINTMENT_GROUPS, authorized_filters, rate, report
from adc.reporting.snapshots import store_snapshot


DAY = {"type": "string", "description": "中国本地日期 YYYY-MM-DD"}
FILTERS = {
    "date_from": DAY, "date_to": DAY,
    "clinic_ids": {"type": "array", "items": {"type": "string"}, "description": "有权门店的编号，省略时沿用当前范围"},
}
COMPARISON = {"comparison_date_from": DAY, "comparison_date_to": DAY}
MONEY_FIELDS = ("revenue", "material_cost", "operating_cost", "net_profit")
REPORT_TOOLS = {
    "operating_metrics": ("查询期间内就诊、预约履约、收退与经营汇总。", FILTERS, "attendance_rate"),
    "compare_performance": ("对比同期间的不同门店，或指定另一个期间进行同口径比较。", {**FILTERS, **COMPARISON}, "business_change"),
    "profit_breakdown": ("查询收入、耗材、费用、净利润和成本类别汇总，可指定对比期间。", {**FILTERS, **COMPARISON}, "business_change"),
    "resource_workload": ("查询牙医实际工作量、诊椅利用率、班次以及预约履约结果。", FILTERS, "workload"),
}


def schema(name, description, properties, required=()):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False},
    }}


DEFINITIONS = [schema(name, description, fields) for name, (description, fields, _) in REPORT_TOOLS.items()] + [
    schema("search_knowledge", "按问题检索 ADC 需求、预约退金、诊疗、结算、经营口径及绩效制度。", {
        "query": {"type": "string", "description": "要检索的制度或业务概念"},
    }, ("query",)),
]


def validate_dates(arguments, defaults, first_name, last_name):
    first, last = arguments.get(first_name), arguments.get(last_name)
    if first is None and last is None:
        return defaults.get(first_name), defaults.get(last_name)
    try:
        first, last = date.fromisoformat(first), date.fromisoformat(last)
    except (TypeError, ValueError):
        raise ApiProblem(400, "VALIDATION_ERROR", "请同时提供有效的开始和结束日期。") from None
    periods_valid(first, last)
    return first, last


def clinic_filter(arguments, defaults):
    if "clinic_ids" not in arguments:
        return defaults["clinic_ids"]
    selected = arguments["clinic_ids"]
    if not isinstance(selected, list) or not selected or len(selected) > 30:
        raise ApiProblem(400, "VALIDATION_ERROR", "请选择至少一个有权门店。")
    if any(type(value) not in (str, int) or not str(value).isascii() or not str(value).isdigit()
           or len(str(value)) > 19 or not 0 < int(value) < 2**63 for value in selected):
        raise ApiProblem(400, "VALIDATION_ERROR", "门店编号无效。")
    return list(dict.fromkeys(map(int, selected)))


def cost_categories(rows, key):
    grouped = defaultdict(Decimal)
    for row in rows:
        grouped[str(row[key])[:64]] += Decimal(row["amount"])
    return [{"category": name, "amount": format(value, ".2f")}
            for name, value in sorted(grouped.items(), key=lambda row: (-row[1], row[0]))[:12]]


def finance_delta(first, second):
    return {key: format(Decimal(first[key]) - Decimal(second[key]), ".2f") for key in MONEY_FIELDS}


def clinic_difference(first, second):
    difference = {"from_clinic": first["clinic_name"], "minus_clinic": second["clinic_name"], **finance_delta(first, second)}
    if Decimal(first["revenue"]) and Decimal(second["revenue"]):
        margin = Decimal(first["net_profit"]) / Decimal(first["revenue"]) - Decimal(second["net_profit"]) / Decimal(second["revenue"])
        difference["profit_margin_percentage_points"] = format(margin * 100, ".2f")
    return difference


def combined_dentist_workload(rows):
    minutes = defaultdict(Decimal)
    visits = Counter()
    names = {}
    for row in rows:
        dentist = row["dentist_id"]
        names[dentist] = row["dentist_name"]
        minutes[dentist] += Decimal(row["minutes"])
        visits[dentist] += row["visits"]
    return [{"dentist_name": names[dentist], "minutes": format(total, ".2f"), "hours": format(total / 60, ".2f"), "visits": visits[dentist]}
            for dentist, total in sorted(minutes.items(), key=lambda row: (-row[1], row[0]))]


def report_projection(name, results, details):
    appointments = {key: value for key, value in results["appointments"].items() if key != "by_clinic"}
    counts = {row["clinic_id"]: row for row in results["appointments"]["by_clinic"]}
    clinics = []
    for row in results["clinics"]:
        office = counts[row["clinic_id"]]
        denominator = sum(office[key] for key in APPOINTMENT_GROUPS[:4])
        clinics.append({
            **{key: row[key] for key in ("clinic_id", "clinic_name", *MONEY_FIELDS, "visits", "work_minutes", "work_hours", "chair_utilization")},
            "appointments": denominator, "attended": office["attended"], "patient_cancelled": office["patient_cancelled"],
            "no_show": office["no_show"], "unprocessed": office["unprocessed"], "unclassified": office["unclassified"],
            "attendance_rate": rate(office["attended"], denominator, incomplete=bool(office["unclassified"])),
            "profit_margin": rate(Decimal(row["net_profit"]), Decimal(row["revenue"])),
            "visit_period_net_received": row["net_received"],
        })
    operations = {key: results["operations"][key] for key in (*MONEY_FIELDS, "profit_margin")}
    operations["visit_period_net_received"] = results["operations"]["net_received"]
    evidence = {
        "appointments": appointments, "receipt_period_financial": results["financial"], "operations": operations,
        "clinics": clinics[:20], "clinic_count": len(clinics),
        "reporting_basis": {
            **results["sources"],
            "receipts": "receipt_period_financial 的实收和退款按资金回执日期统计。",
            "visit_period_net_received": "按就诊期间归属的主单净额，和回执日期口径分别统计。",
        },
    }
    if name == "profit_breakdown":
        evidence.update({
            "material_categories": cost_categories(details["material_cost"], "material_name"),
            "expense_categories": cost_categories(details["operating_cost"], "expense_category"),
            "cost_category_limit": 12,
        })
    if name in {"profit_breakdown", "compare_performance"} and len(clinics) == 2:
        evidence["clinic_finance_difference"] = clinic_difference(*clinics)
    if name == "resource_workload":
        workload = results["workload"]
        combined = combined_dentist_workload(workload["dentists"])
        evidence.update({
            "resources": results["resources"], "dentist_workload": workload["dentists"][:12],
            "dentist_workload_across_scope": combined[:12], "dentist_count": len(combined),
            "total_work_hours": workload["total_hours"],
        })
    return evidence


def period_changes(current, prior):
    earlier = {row["clinic_id"]: row for row in prior["clinics"]}
    offices = []
    for row in current["clinics"]:
        old = earlier.get(row["clinic_id"])
        if old is None:
            continue
        delta = finance_delta(row, old)
        rates = (row["attendance_rate"], old["attendance_rate"])
        if all(item["availability"] == "AVAILABLE" for item in rates):
            delta["attendance_percentage_points"] = format((Decimal(rates[0]["value"]) - Decimal(rates[1]["value"])) * 100, ".2f")
        offices.append({"clinic_id": row["clinic_id"], **delta})
    return {
        "selected_period": {key: current[key] for key in ("date_from", "date_to")},
        "comparison_baseline": {key: prior[key] for key in ("date_from", "date_to")},
        "operations_change": finance_delta(current["operations"], prior["operations"]), "by_clinic": offices,
    }


class Reports:
    def __init__(self, principal, defaults, cutoff):
        self.principal = principal
        self.defaults = defaults
        self.cutoff = cutoff
        self.sources = {}
        self.periods = []
        self.records = {}
        self.selections = {}
        self.evidence = {}
        self.tables = []

    def run(self, name, arguments):
        _, allowed, metric = REPORT_TOOLS[name]
        if arguments.keys() - allowed.keys():
            raise ApiProblem(400, "VALIDATION_ERROR", "查询参数包含无法使用的字段。")
        first, last = validate_dates(arguments, self.defaults, "date_from", "date_to")
        query = {
            "date_from": first, "date_to": last, "clinic_ids": clinic_filter(arguments, self.defaults),
            "dentist_ids": self.defaults["dentist_ids"],
        }
        requested_clinics, dentists = authorized_filters(self.principal, query)
        query.update(clinic_ids=requested_clinics, dentist_ids=dentists)
        current = self.period(name, metric, query)
        periods = [current]
        selection = dict(query)
        if "comparison_date_from" in allowed:
            start, end = validate_dates(arguments, self.defaults, "comparison_date_from", "comparison_date_to")
            if start is not None:
                periods.append(self.period(name, metric, {**query, "date_from": start, "date_to": end}))
                selection.update(comparison_date_from=start, comparison_date_to=end)
        self.selections[current["source_id"]] = selection
        if name == "profit_breakdown":
            rows = [[item["date_from"], item["date_to"], *[item["operations"][key] for key in MONEY_FIELDS]] for item in periods]
            self.tables = [{"title": "经营金额构成（元）", "columns": ["开始", "结束", "收入", "耗材成本", "经营费用", "净利润"], "rows": rows}]
        outcome = {"reports": periods}
        if len(periods) == 2:
            outcome["changes"] = period_changes(*periods)
            self.evidence[current["source_id"]].append(outcome["changes"])
        return outcome

    def period(self, name, metric, query):
        fresh_scope(self.principal, query)
        key = (query["date_from"], query["date_to"], tuple(query["clinic_ids"]), tuple(query["dentist_ids"]))
        entry = self.records.get(key)
        if entry is None:
            if len(self.records) >= 6:
                raise ApiProblem(400, "VALIDATION_ERROR", "本轮报表范围过多，请缩小查询范围。")
            with consistent_read():
                metadata, results, details = report(self.principal, query, self.cutoff)
            token = store_snapshot(self.principal, metadata, details, results=results)
            source_id = f"report-{len(self.records) + 1}"
            interval = {key: metadata[key] for key in ("date_from", "date_to", "as_of", "scope")}
            period = {
                **interval, "source_id": source_id,
                "reference": report_reference(self.principal, metadata, token),
                "metrics": approved_metrics(metric, results, details)[:16],
                "summary": results["operations"],
            }
            source = {
                "id": source_id, "title": f"经营原报表 {metadata['date_from']} 至 {metadata['date_to']}",
                "summary": "经过门店授权的经营汇总。原报表保留同一筛选范围和统计截止。",
                "reference": "", "version": metadata["as_of"],
            }
            self.periods.append(period)
            self.sources[source_id] = source
            entry = (source_id, interval, results, details, query)
            self.records[key] = entry
        source_id, interval, results, details, _ = entry
        projection = report_projection(name, results, details)
        projection["calendar_days"] = (query["date_to"] - query["date_from"]).days + 1
        self.evidence.setdefault(source_id, []).append(projection)
        return {"source_id": source_id, **interval, **projection}

    def conversation_scope(self, citations):
        return next((self.selections[key] for key in citations if key in self.selections), self.defaults)

    def recheck(self):
        fresh_scope(self.principal, self.defaults)
        for *_, query in self.records.values():
            fresh_scope(self.principal, query)
