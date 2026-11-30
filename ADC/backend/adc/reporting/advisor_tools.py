from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.utils.timezone import now

from adc.common.http import ApiProblem
from adc.identity.models import Clinic
from adc.knowledge.models import KnowledgeDocument
from adc.knowledge.permissions import require_staff
from adc.knowledge.search import retrieve_uploaded, safe_excerpt
from adc.reporting.assistant_knowledge import retrieve
from adc.reporting.assistant_tools import COMPARISON, DEFINITIONS, FILTERS, Reports, clinic_filter, schema, validate_dates
from adc.reporting.business_metrics import APPOINTMENT_GROUPS, collect
from adc.reporting.operations_service import appointment_metrics, authorized_filters
from adc.reporting.period_locks import BUSINESS_ZONE
from adc.reporting.permissions import QUERY


BOOKING_ROLES = ("CLINIC_MANAGER", "FRONT_DESK", "DENTIST", "HQ_SCHEDULER", QUERY)
CENTS = Decimal("0.01")
NAME = {"type": "string"}
CATEGORY = {"type": "string", "enum": KnowledgeDocument.Category.values}
LABELS = {
    "search_knowledge": "检索知识资料", "operating_metrics": "查询经营总览",
    "compare_performance": "对比门店与期间", "profit_breakdown": "分析收入成本与利润",
    "expense_details": "查询费用明细", "resource_workload": "查询牙医工作量与诊椅利用",
    "quarter_performance": "查询已确认的绩效", "appointment_overview": "查询预约与履约",
    "own_workload": "查询本人工作量", "cost_scenario": "测算成本变动情景",
}


def cents(value):
    return format(value.quantize(CENTS, rounding=ROUND_HALF_UP), ".2f")


def cost_scenario(period, target, change_percent, category=None):
    try:
        percentage = Decimal(str(change_percent))
    except InvalidOperation:
        raise ApiProblem(400, "VALIDATION_ERROR", "请提供有效的成本变化百分比。") from None
    if not percentage.is_finite() or not -100 <= percentage <= 500 or target not in {"material_cost", "operating_cost"}:
        raise ApiProblem(400, "VALIDATION_ERROR", "请选择耗材或经营费用，成本变化应在 -100% 到 500% 之间。")
    operation = period["operations"]
    baseline = operation[target]
    if category:
        field = "material_categories" if target == "material_cost" else "expense_categories"
        baseline = next((item["amount"] for item in period[field] if item["category"] == category), None)
        if baseline is None:
            raise ApiProblem(400, "VALIDATION_ERROR", "该期没有匹配的类别，请先查询费项名称及金额。")
    cost = Decimal(baseline)
    profit = Decimal(operation["net_profit"])
    changed = (cost * (1 + percentage / 100)).quantize(CENTS, rounding=ROUND_HALF_UP)
    return {
        "kind": "hypothetical", "baseline_report": period["source_id"], "change_percent": str(percentage),
        "target": target, "category": category, "baseline_cost": cents(cost), "simulated_cost": cents(changed),
        "baseline_profit": cents(profit), "simulated_profit": cents(profit + cost - changed),
        "profit_difference": cents(cost - changed), "other_factors": "营业收入及其余成本费用保持不变。",
    }


def clinic_list(principal, roles):
    scope = principal.clinic_scope(*roles)
    clinics = Clinic.objects.all()
    if scope is not None:
        clinics = clinics.filter(pk__in=scope)
    return dict(clinics.order_by("pk").values_list("pk", "clinic_name"))


class AdvisorTools:
    def __init__(self, principal, selected=None):
        self.principal = principal
        require_staff(principal)
        self.cutoff = now()
        self.today = self.cutoff.astimezone(BUSINESS_ZONE).date()
        self.knowledge_clinics = selected
        self.operations = clinic_list(principal, (QUERY,))
        self.booking = clinic_list(principal, BOOKING_ROLES)
        finance_selection = [clinic for clinic in (selected or self.operations) if clinic in self.operations]
        self.report_unavailable = bool(selected and self.operations and not finance_selection)
        if selected and not set(selected).intersection(self.booking):
            self.booking = {}
        self.defaults = {
            "date_from": self.today.replace(day=1), "date_to": self.today,
            "clinic_ids": finance_selection, "dentist_ids": [],
        }
        if self.operations and not self.report_unavailable:
            clinics, dentists = authorized_filters(principal, self.defaults)
            self.defaults.update(clinic_ids=clinics, dentist_ids=dentists)
        self.reports = Reports(principal, self.defaults, self.cutoff)
        self.sources = {}
        self.evidence = {}
        self.suggestions = []
        self.follow_up_focus = []

    def definitions(self):
        definitions = [
            schema("search_knowledge", "按语义检索制度、操作手册或指标定义，可按知识分类筛选。", {
                "query": NAME, "category": CATEGORY, "clinic_ids": FILTERS["clinic_ids"],
            }, ("query",)),
        ]
        if self.booking:
            definitions += [schema("appointment_overview", "按当前岗位和门店范围统计正式预约量、取消、爽约和实际就诊。", FILTERS)]
        if self.principal.job_code == "DENTIST" and self.booking:
            definitions += [schema("own_workload", "查询登录牙医本人的实际工作时长与就诊量。", FILTERS)]
        if self.operations and not self.report_unavailable:
            definitions += [item for item in DEFINITIONS if item["function"]["name"] != "search_knowledge"]
            definitions += [
                schema("expense_details", "查询经营费用分项与摊入金额，可筛选费用类别并比较两个期间。", {
                    **FILTERS, **COMPARISON, "category": NAME,
                }),
                schema("quarter_performance", "查询指定期间覆盖的已确认季度绩效及授权店牙医的经营贡献。", FILTERS),
                schema("cost_scenario", "用授权报表的实际基准，以其他因素不变测算成本变化后的利润。", {
                    **FILTERS, "target": {"type": "string", "enum": ["material_cost", "operating_cost"]},
                    "change_percent": {"type": "number"}, "category": NAME,
                }, ("target", "change_percent")),
            ]
        return definitions

    def knowledge(self, args):
        query, category = args.get("query"), args.get("category")
        if not isinstance(query, str) or not query.strip() or len(query) > 400:
            raise ApiProblem(400, "VALIDATION_ERROR", "请提供不超过 400 字的检索问题。")
        if category is not None and category not in KnowledgeDocument.Category.values:
            raise ApiProblem(400, "VALIDATION_ERROR", "请选择有效的知识分类。")
        selected = self.knowledge_clinics
        if "clinic_ids" in args:
            selected = clinic_filter(args, self.defaults)
        uploaded = retrieve_uploaded(self.principal, query, clinics=selected, category=category, limit=4)
        baseline = retrieve(safe_excerpt(query), limit=3) if category not in {"MANAGEMENT", "REFERENCE", "OTHER"} else []
        matches = [*uploaded, *baseline]
        self.sources.update((item["id"], item) for item in matches)
        return {"matches": matches}

    def filtered_booking(self, args):
        default_clinics = [clinic for clinic in (self.knowledge_clinics or self.booking) if clinic in self.booking]
        clinics = clinic_filter(args, {"clinic_ids": default_clinics})
        if not clinics or set(clinics) - self.booking.keys():
            raise ApiProblem(403, "PERMISSION_DENIED", "当前账号无权查询这些门店。")
        first, last = validate_dates(args, self.defaults, "date_from", "date_to")
        dentists = [self.principal.employee_id] if self.principal.job_code == "DENTIST" else []
        return first, last, clinics, dentists

    def local_metrics(self, name, args):
        first, last, clinics, dentists = self.filtered_booking(args)
        if name == "appointment_overview":
            counts = appointment_metrics(first, last, self.cutoff, clinics, dentists,
                                         {key: [] for key in ("appointments", *APPOINTMENT_GROUPS)})
            counts["total_appointments"] = sum(counts[key] for key in APPOINTMENT_GROUPS)
            result = {"appointments": counts}
        else:
            start = datetime.combine(first, time.min, tzinfo=BUSINESS_ZONE)
            end = datetime.combine(last + timedelta(days=1), time.min, tzinfo=BUSINESS_ZONE)
            data, _ = collect(first, last, start, end, self.cutoff, clinics, dentists, self.today)
            result = {"workload": {key: data["workload"][key] for key in ("total_minutes", "total_hours")},
                      "by_clinic": [{key: row[key] for key in ("clinic_name", "hours", "minutes", "visits")}
                                    for row in data["workload"]["dentists"]]}
        source = f"summary-{len(self.evidence) + 1}"
        summary = {"id": source, "title": LABELS[name], "date_from": first.isoformat(), "date_to": last.isoformat(),
                   "clinics": [self.booking[clinic] for clinic in clinics], "scope": {"clinic_ids": clinics}, **result}
        self.sources[source] = {"id": source, "title": LABELS[name], "summary": "按当前岗位及授权范围查询的业务汇总。"}
        self.evidence[source] = summary
        return summary

    def finance_details(self, name, args):
        category = args.get("category")
        fields = {key: value for key, value in args.items() if key in FILTERS or key in COMPARISON}
        outcome = self.reports.run("profit_breakdown" if name != "quarter_performance" else "operating_metrics", fields)
        for period in outcome["reports"]:
            record = next(entry for entry in self.reports.records.values() if entry[0] == period["source_id"])
            _, _, results, details, _ = record
            if name == "quarter_performance":
                period["confirmed_quarters"] = results["performance"][:8]
                period["dentist_contributions"] = details["performance"][:18]
            if name == "expense_details":
                values = [row for row in details["operating_cost"] if not category or row["expense_category"] == category]
                period["expense_rows"] = [{
                    **{key: safe_excerpt(str(row[key])) for key in ("clinic_name", "period", "expense_category", "scope")},
                    "period_ledger_baseline": row["recorded_amount"], "allocated_in_report": row["amount"],
                } for row in values[:24]]
                period["expense_basis"] = "period_ledger_baseline 已折算到所选期间，不是季度原额。allocated_in_report 是本次计入报表的费用。"
                period["expense_row_count"] = len(values)
                categories = sorted(period["expense_categories"], key=lambda item: Decimal(item["amount"]), reverse=True)
                self.follow_up_focus.append({
                    "scope": period["scope"], "period": [period["date_from"], period["date_to"]],
                    "category_selected": category,
                    "largest_expense_category": categories[0]["category"] if categories else None,
                })
            self.reports.evidence[period["source_id"]].append(period)
        if name == "cost_scenario":
            case = cost_scenario(outcome["reports"][0], args.get("target"), args.get("change_percent"), category)
            self.reports.evidence[case["baseline_report"]].append(case)
            self.suggestions.append(case)
            return case
        return outcome

    def run(self, name, args):
        if name == "search_knowledge":
            return self.knowledge(args)
        if name in {"appointment_overview", "own_workload"}:
            return self.local_metrics(name, args)
        if name in {"expense_details", "quarter_performance", "cost_scenario"}:
            return self.finance_details(name, args)
        return self.reports.run(name, args)
