"""Retrieve approved ADC requirement and operating excerpts for assistant use."""

from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from math import fsum, log
from pathlib import Path
import re
from unicodedata import normalize
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parents[3]
REQUIREMENTS = "specs/001-adc-system/spec.md"
ORIGINAL_CASE = "usecase/ADC项目业务细节与开发说明书_V1.0_上下文基线(1).docx"
CASE_EXCERPTS = {
    "[原始] ADC位于广东省": ("case-network", "广东诊所数量与扩张目标"),
    "[原始] 总部关切三件事": ("case-oversight", "总部经营监督目标"),
    "[原始] ADC拟跟踪牙医": ("case-performance", "牙医季度收支与激励基金目标"),
}
DECISIONS = "usecase/ADC_开发基线_业务决策与验收记录.md"
GUIDE = "使用说明.md"
METRICS = "docs/verification/task07-operations.md"
BASELINE = "ADC V1.2"
MAX_RESULTS = 6
MAX_QUERY_LENGTH = 400
MAX_EXCERPT_LENGTH = 480

# Explicitly approved business clauses, decisions and operating excerpts.
REQUIREMENT_IDS = (
    {2, 8, 9, 10, 11, 212, 213}
    | set(range(101, 105))
    | set(range(201, 211))
    | set(range(301, 310))
    | set(range(401, 411))
    | set(range(501, 504))
    | set(range(601, 608))
    | set(range(701, 708))
)
REQUIREMENT_TITLES = {
    "FR-103": "跨店班次转场与时间冲突",
    "FR-202": "可约时段与牙椅容量",
    "FR-203": "临时占位及预约金支付",
    "FR-205": "预约未确认的预约金退款",
    "FR-206": "患者改期截止与工作日历",
    "FR-207": "诊所原因改期或取消全额退款",
    "FR-208": "预约取消和预约金退款档位",
    "FR-209": "爽约预约金留存与人工核实",
    "FR-210": "预约金退款回执与重试",
    "FR-304": "实际接诊开始后退还预约金",
    "FR-306": "追加治疗的患者同意及计费",
    "FR-401": "开立唯一结算主单",
    "FR-403": "中止就诊的零元主单",
    "FR-405": "净实收、应计金额、欠款与应退余额",
    "FR-407": "沿用原主单办理差额补收和退款",
    "FR-408": "诊疗退款回执、原路退回与重试",
    "FR-602": "最终预约归期及履约指标共享分母",
    "FR-603": "预约取消率、实际就诊率及两率分母",
    "FR-604": "经营报表收入和诊疗量的口径",
    "FR-702": "季度归集和跨季度就诊",
    "FR-703": "季度共同费用按分钟分摊",
    "FR-704": "季度净利润与公司基金",
    "FR-705": "季度绩效核算、复核及确认",
    "FR-706": "已确认季度的差额修订",
}
DECISION_IDS = {
    "Q01", "Q02-1", "Q02-2", "Q02-3", "Q02-4", "Q03-1", "Q03-2", "Q04",
    "R01", "R02", "R03", "R04", "R05", "R06", "R07",
}
GUIDE_EXCERPTS = {
    "| 员工工作台 |": ("guide-workspace", "员工工作台"),
    "| 患者档案与接诊 |": ("guide-visit", "患者档案与接诊"),
    "| 结算队列 |": ("guide-billing", "结算队列"),
    "- 总部排班账号进入": ("guide-schedule", "跨店排班与批量发布"),
    "- 在「预约日历」选择": ("guide-calendar", "预约日历"),
    "从「经营与配置 → 绩效管理」选期间和版本。": ("guide-performance", "选择季度绩效期间与版本"),
    "1. 在「首页」点「立即预约」": ("guide-mini-booking", "小程序预约"),
    "2. 回到「预约」打开本人预约。": ("guide-mini-change", "小程序预约详情"),
    "3. 在「我的」查看待就诊数量": ("guide-mini-account", "小程序我的与诊疗费用单"),
    "通过「查看或调整分析范围」": ("guide-assistant-filters", "经营智能助手分析范围与报表回查"),
}
METRIC_EXCERPTS = {
    "- 营业收入：": ("metric-revenue", "营业收入"),
    "- 诊疗成本：": ("metric-treatment-cost", "诊疗成本"),
    "- 经营费用：": ("metric-operating-expenses", "经营费用"),
    "- 净利润：": ("metric-profit", "净利润"),
    "- 牙医工作量：": ("metric-workload", "牙医工作量"),
    "- 资源利用：": ("metric-utilization", "资源利用率"),
    "- 趋势：": ("metric-trend", "经营指标趋势"),
}
REQUIREMENT_BULLET = re.compile(r"^- \*\*(FR-(\d{3}))\*\* — (.+)$")
REQUIREMENT_ROW = re.compile(r"^\| (FR-(\d{3})) \| (.*?) \|")
DECISION_ROW = re.compile(r"^\| ((?:Q|R)\d{2}(?:-\d)?) \| (.*?) \|")
MARKDOWN_LINK = re.compile(r"\s*\[[^\]\n]+\]\([^)\n]+\)")
SENSITIVE_EXAMPLE = re.compile(
    r"\b(?:demo\.[a-z0-9._-]+|adc-(?:preview|demo)[\w-]*|sk-[a-z0-9_-]{8,}|1[3-9]\d{9})\b"
    r"|(?:密钥|密码|令牌)\s*[:：=]",
    re.IGNORECASE,
)
WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*|[\u3400-\u9fff]+")
QUESTION_TERMS = re.compile(
    r"请问|帮我|告诉我|是什么|怎么|如何|什么|多少|哪些|是否|可以|查询|规则|计算|合成"
)


@dataclass(frozen=True)
class Excerpt:
    id: str
    title: str
    summary: str
    reference: str
    version: str


def _lines(relative_path):
    path = ROOT / relative_path
    try:
        if path.resolve().is_relative_to(ROOT):
            return path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        pass
    return []


def _excerpt(identifier, title, text, path, line, version):
    summary = MARKDOWN_LINK.sub("", text).strip()
    if summary and len(summary) <= MAX_EXCERPT_LENGTH and not SENSITIVE_EXAMPLE.search(f"{title}\n{summary}"):
        return Excerpt(identifier, title, summary, f"{path}#L{line}", version)
    return None


def _requirement_excerpts():
    section = ""
    version = BASELINE
    for number, line in enumerate(_lines(REQUIREMENTS), 1):
        if line.startswith(("#### ", "## ")):
            section = line.split(" ", 1)[1]
            if section == "B 方案补充需求":
                version = f"{BASELINE} · 2026-11-25"
        match = REQUIREMENT_BULLET.match(line) or REQUIREMENT_ROW.match(line)
        if match and int(match[2]) in REQUIREMENT_IDS:
            identifier, _, summary = match.groups()
            title = REQUIREMENT_TITLES.get(identifier, section)
            yield _excerpt(identifier, f"{identifier} · {title}", summary, REQUIREMENTS, number, version)


def _decision_excerpts():
    section = ""
    for number, line in enumerate(_lines(DECISIONS), 1):
        if line.startswith("## "):
            section = line[3:]
        match = DECISION_ROW.match(line)
        if match and match[1] in DECISION_IDS and section in {"决策", "阶段 6 补充批准"}:
            yield _excerpt(match[1], f"{match[1]} · {section}", match[2], DECISIONS, number, BASELINE)


def _case_excerpts():
    """Use the original case facts transcribed in the V1.0 baseline."""
    path = (ROOT / ORIGINAL_CASE).resolve()
    if not path.is_relative_to(ROOT):
        return
    try:
        with ZipFile(path) as document:
            member = document.getinfo("word/document.xml")
            if member.file_size > 2_000_000:
                return
            tree = ElementTree.fromstring(document.read(member))
    except (OSError, BadZipFile, KeyError, ElementTree.ParseError):
        return
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    for index, paragraph in enumerate(tree.findall(".//w:body//w:p", ns), 1):
        text = "".join(node.text or "" for node in paragraph.findall(".//w:t", ns))
        for prefix, (identifier, title) in CASE_EXCERPTS.items():
            if text.startswith(prefix) and len(text) <= MAX_EXCERPT_LENGTH and not SENSITIVE_EXAMPLE.search(text):
                yield Excerpt(identifier, title, text.removeprefix("[原始] "), f"{ORIGINAL_CASE}#p{index}", "ADC V1.0 · 案例背景")


def _document_excerpts(path, selections, version):
    for number, line in enumerate(_lines(path), 1):
        for prefix, (identifier, title) in selections.items():
            if prefix.startswith("| ") and line.startswith(prefix):
                text = line.split("|")[2]
            elif prefix.startswith(("从「", "通过「")) and prefix in line:
                text = line[line.index(prefix):]
                if prefix.startswith("从「"):
                    text = prefix
            elif line.startswith(prefix):
                text = re.sub(r"^(?:- |\d+\. )", "", line)
            else:
                continue
            yield _excerpt(identifier, title, text, path, number, version)
            break


def _terms(text):
    tokens = set()
    for word in WORD.findall(normalize("NFKC", text).lower()):
        if word.isascii():
            if len(word) > 1:
                tokens.add(word)
            continue
        for length in (2, 3, 4):
            tokens.update(word[start:start + length] for start in range(len(word) - length + 1))
    return tokens


@lru_cache(maxsize=1)
def _index():
    excerpts = (
        *_case_excerpts(),
        *_requirement_excerpts(),
        *_decision_excerpts(),
        *_document_excerpts(GUIDE, GUIDE_EXCERPTS, BASELINE),
        *_document_excerpts(METRICS, METRIC_EXCERPTS, f"{BASELINE} · 2026-11-27"),
    )
    documents = []
    counts = Counter()
    for excerpt in excerpts:
        if excerpt is None:
            continue
        title_terms = _terms(excerpt.title)
        document_terms = _terms(excerpt.summary) | title_terms
        documents.append((excerpt, title_terms, document_terms))
        counts.update(document_terms)
    # Favor longer phrases and phrases that occur in fewer excerpts.
    weights = {
        term: (1 + log((len(documents) + 1) / (count + 1))) * (len(term) - 1)
        for term, count in counts.items()
    }
    return documents, weights


def retrieve(query: str, limit: int = 4) -> list[dict[str, str]]:
    """Order cited excerpts by Chinese phrase and clause-number relevance."""
    if limit <= 0:
        return []
    terms = _terms(QUESTION_TERMS.sub(" ", query[:MAX_QUERY_LENGTH]))
    if not terms:
        return []

    documents, weights = _index()
    ranked = []
    for excerpt, title_terms, document_terms in documents:
        score = fsum(weights[term] for term in terms & document_terms)
        score += 0.8 * fsum(weights[term] for term in terms & title_terms)
        if excerpt.id.lower() in terms:
            score += 60
        if score:
            ranked.append((score, excerpt))
    ranked.sort(key=lambda item: (-item[0], item[1].id))
    if not ranked:
        return []

    threshold = ranked[0][0] * 0.18
    return [
        asdict(excerpt)
        for score, excerpt in ranked[:min(limit, MAX_RESULTS)]
        if score >= threshold
    ]
