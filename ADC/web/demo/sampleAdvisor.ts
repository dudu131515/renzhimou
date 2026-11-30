import { ApiError, type request } from "../src/shared/api";
import { canManageKnowledge, type StaffIdentity } from "../src/shared/navigation";
import type { AdvisorConversation, AdvisorMessage, AdvisorResult } from "../src/features/operations/AdvisorPage";
import type { KnowledgeChunk, KnowledgeDocument } from "../src/features/operations/KnowledgePage";
import { addDays } from "../src/features/schedule/types";
import { sampleDate, sampleTime } from "./sampleWorkspace";

type FileRecord = KnowledgeDocument & { chunks: KnowledgeChunk[] };
type Chat = AdvisorConversation & { owner: string; scope: string; messages: AdvisorMessage[] };
type Analysis = { periods: {date_from: string; date_to: string; reference: string}[] };
type Finance = AdvisorResult["periods"][number]["summary"];
type Report = {operations: Finance; clinics: (Finance & {clinic_name: string})[]};
const root = "/advisor";
const reportRoot = "/reports/operations/assistant";
const money = new Intl.NumberFormat("zh-CN", {style: "currency", currency: "CNY"});
const topic = [
  ["预约管理制度", "预约管理制度.pdf", "RULES", "患者原因普通取消", "满 24 小时全退，满 2 小时且不足 24 小时退半。", "page"],
  ["经营指标说明", "经营指标说明.docx", "METRICS", "预约履约与取消率", "患者主动取消率与实际就诊率使用相同分母，诊所原因取消单列。", ""],
  ["预约与经营复盘流程", "预约与经营复盘流程.pptx", "WORKFLOW", "门店履约复盘", "先核对期间与共享分母，再比较分类数量和比例。", "slide"],
] as const;

export function sampleClinicNumber(id: string) {
  if (id === "central") return 1;
  if (id === "river") return 2;
  return Number(id);
}

function sourceFor(document: FileRecord, chunk: KnowledgeChunk) {
  return { ...chunk, id: "kb-" + chunk.id, summary: chunk.text, title: document.title,
    filename: document.filename, version: "V" + document.version, reference: root + "/knowledge/chunks/" + chunk.id };
}

async function prepareReport(question: string, clinicIds: string[], transport: typeof request, prior?: AdvisorMessage) {
  const month = sampleDate.slice(0, 8) + "01";
  const previousEnd = addDays(month, -1);
  const previousStart = previousEnd.slice(0, 8) + "01";
  const earlierPeriod = prior?.result?.periods?.[0];
  const previousMonth = /上个?月|上一个月/.test(question);
  const date_from = previousMonth ? previousStart : earlierPeriod?.date_from ?? month;
  const date_to = previousMonth ? previousEnd : earlierPeriod?.date_to ?? sampleDate;
  const compare = /变化|对比|比较/.test(question) && date_from > previousEnd;
  const analysis = await transport<Analysis>(reportRoot + "/analysis", {
    method: "POST", actionKey: crypto.randomUUID(), body: {metric: "business_change", clinic_ids: clinicIds,
      date_from, date_to, ...(compare ? {comparison_date_from: previousStart, comparison_date_to: previousEnd} : {})},
  });
  const reports = await Promise.all(analysis.periods.map(period => transport<Report>(
    reportRoot + "/report?" + new URLSearchParams({reference: period.reference}),
  )));
  return {
    periods: analysis.periods.map((period, index) => ({...period, source_id: period.reference, summary: reports[index].operations})),
    clinics: reports[0]?.clinics ?? [],
  };
}

export function createSampleAdvisor() {
  const documents: FileRecord[] = topic.map(([title, filename, category, heading, text, kind], i) => ({
    id: "sample-document-" + i, document_group: "sample-group-" + i, version: 1,
    title, filename, category, clinic_ids: [], version_note: "初始发布", status: "READY",
    progress: 100, size: 84000 - i * 24000, error: "", chunk_count: 1, is_current: true,
    created_at: sampleTime, changed_at: sampleTime,
    chunks: [{ id: i + 1, text, heading, location_kind: kind, location_number: kind ? 1 : null }],
  }));
  const chats: Chat[] = [];
  let nextChunk = documents.length;
  let nextMessage = 0;

  function fail(status: number, message: string): never {
    const code = status === 403 ? "PERMISSION_DENIED" : status === 404 ? "NOT_FOUND" : "VALIDATION_ERROR";
    throw new ApiError(status, { code, message });
  }

  return async (url: string, details: Parameters<typeof request>[1], identity: StaffIdentity, transport: typeof request) => {
    const [route, query] = url.split("?");
    const method = details?.method ?? "GET";
    const [, , section, id, action] = route.split("/");
    const parameters = new URLSearchParams(query);
    const clinics = identity.clinics.map(row => ({id: sampleClinicNumber(row.clinic_id), name: row.name, key: row.clinic_id}));
    const hasAllClinics = Object.values(identity.role_clinic_ids ?? {}).some(ids => ids === null);
    const accessible = new Set(clinics.map(row => row.id));
    const canRead = (document: FileRecord, selected?: number[]) => document.is_current && document.status === "READY"
      && (!document.clinic_ids.length || (!selected && hasAllClinics)
        || document.clinic_ids.some(clinic => selected ? selected.includes(clinic) : accessible.has(clinic)));
    const canEdit = (document: FileRecord) => hasAllClinics
      || (document.clinic_ids.length > 0 && document.clinic_ids.every(clinic => accessible.has(clinic)));
    function validatedClinics(ids: unknown): number[] {
      if (!Array.isArray(ids) || ids.some(id => typeof id !== "number" || !Number.isSafeInteger(id) || id <= 0)) {
        fail(400, "请选择有效的门店。");
      }
      if ((!ids.length && !hasAllClinics) || ids.some(id => !accessible.has(id))) fail(403, "门店范围超出当前授权。");
      return [...new Set(ids)];
    }
    if (section === "knowledge") {
      if (id === "chunks") {
        const document = documents.find(row => canRead(row) && row.chunks.some(chunk => chunk.id === Number(action)));
        const chunk = document?.chunks.find(row => row.id === Number(action));
        if (!document || !chunk) fail(404, "找不到可访问的知识来源。");
        return { ...chunk, summary: chunk.text, title: document.title, filename: document.filename, version: "V" + document.version };
      }
      if (!canManageKnowledge(identity)) fail(403, "知识库由总部员工维护。");
      const documentId = action;
      const record = documents.find(row => row.id === documentId && canEdit(row));
      const extension = route.split("/")[5];
      if (method === "GET" && !documentId) {
        const visible = documents.filter(canEdit);
        const page = Number(parameters.get("page") || 1);
        return { overview: { total: visible.length, ready: visible.filter(row => row.status === "READY").length,
          processing: 0, failed: visible.filter(row => row.status === "FAILED").length },
          clinic_options: clinics.map(({id, name}) => ({id, name})), can_share_all: hasAllClinics,
          page, page_size: 24, documents: visible.slice((page - 1) * 24, page * 24) };
      }
      if (method === "POST" && details?.body instanceof FormData) {
        const file = details.body.get("file");
        if (!(file instanceof File)) fail(400, "请选择文件。");
        if (documentId && !record) fail(404, "找不到可访问的知识文件。");
        const clinicIds = validatedClinics(JSON.parse(String(details.body.get("clinic_ids") || "[]")));
        if (!/\.(pdf|docx|pptx|txt|md)$/i.test(file.name)) fail(400, "请选择 PDF、DOCX、PPTX、TXT 或 MD 文件。");
        if (file.size === 0 || file.size > 12 * 1024 ** 2) fail(400, "单个文件应在 12 MB 以内，且不能为空。");
        const uploaded = topic.find(item => file.name === item[1] || file.name === "预约管理制度-V2.pdf" && item[2] === "RULES");
        const text = uploaded?.[4] ?? (/\.(txt|md)$/i.test(file.name) ? await file.text() : "");
        const chunk: KnowledgeChunk = { id: ++nextChunk, text: text.slice(0, 430), heading: uploaded?.[3] ?? "",
                                        location_kind: uploaded?.[5] ?? "", location_number: uploaded?.[5] ? 1 : null };
        const isVersion = extension === "versions" && record;
        const versions = isVersion ? documents.filter(row => row.document_group === record.document_group) : [];
        const time = new Date().toISOString();
        const row: FileRecord = {
          id: "sample-document-" + crypto.randomUUID(), document_group: isVersion ? record.document_group : crypto.randomUUID(),
          version: isVersion ? Math.max(...versions.map(row => row.version)) + 1 : 1, filename: file.name,
          title: String(details.body.get("title") || file.name.replace(/\.[^.]+$/, "")),
          category: String(details.body.get("category")) as FileRecord["category"],
          clinic_ids: clinicIds, version_note: String(details.body.get("version_note") ?? ""),
          status: text ? "READY" : "FAILED", is_current: Boolean(text), chunk_count: text ? 1 : 0, chunks: text ? [chunk] : [],
          progress: text ? 100 : 0, size: file.size, error: text ? "" : "未取得可用文本。请上传 TXT、MD 或交付资料中的知识文件。",
          created_at: time, changed_at: time,
        };
        if (text) {
          for (const row of versions.filter(item => item.is_current)) {
            Object.assign(row, { status: "DISABLED", is_current: false, changed_at: time });
          }
        }
        documents.unshift(row);
        details.onUploadProgress?.(100);
        return row;
      }
      if (!record) fail(404, "找不到可访问的知识文件。");
      if (method === "DELETE") { documents.splice(documents.indexOf(record), 1); return undefined; }
      if (method === "PATCH") {
        const metadata = details?.body as {title?: string; category?: FileRecord["category"]; version_note?: string; clinic_ids?: number[]};
        const clinicIds = metadata.clinic_ids === undefined ? record.clinic_ids : validatedClinics(metadata.clinic_ids);
        Object.assign(record, metadata, {clinic_ids: clinicIds, changed_at: new Date().toISOString()});
      }
      if (extension === "disable") Object.assign(record, { status: "DISABLED", is_current: false, progress: 0, changed_at: new Date().toISOString() });
      if (extension === "reparse" && record.chunks.length) {
        if (documents.some(row => row.document_group === record.document_group && row.version > record.version)) {
          fail(400, "只能重新解析最新版本。");
        }
        for (const version of documents.filter(item => item.document_group === record.document_group && item.id !== record.id)) {
          Object.assign(version, { status: "DISABLED", is_current: false });
        }
        Object.assign(record, { status: "READY", is_current: true, progress: 100, changed_at: new Date().toISOString() });
      }
      return { ...record, chunk_page: 1, chunk_page_size: 24 };
    }
    if (section !== "conversations" || !url.startsWith(root)) return undefined;
    const scope = JSON.stringify([identity.job_code, [...identity.capabilities].sort().map(role => [role, identity.role_clinic_ids?.[role] ?? null])]);
    const owns = (chat: Chat) => chat.owner === identity.account_id && chat.scope === scope;
    if (!id) {
      if (method === "GET") {
        const page = Number(parameters.get("page") || 1);
        const rows = chats.filter(owns).sort((a, b) => b.updated_at.localeCompare(a.updated_at));
        return { conversations: rows.slice((page - 1) * 30, page * 30), has_more: rows.length > page * 30 };
      }
      const chat = { id: crypto.randomUUID(), owner: identity.account_id, scope, title: "新对话", messages: [],
                     created_at: new Date().toISOString(), updated_at: new Date().toISOString() };
      chats.unshift(chat);
      return chat;
    }
    const chat = chats.find(row => row.id === id && owns(row));
    if (!chat) fail(404, "找不到可访问的对话。");
    if (method === "DELETE") { chats.splice(chats.indexOf(chat), 1); return undefined; }
    if (method === "GET") {
      const before = Number(parameters.get("before") || Infinity);
      const rows = chat.messages.filter(message => message.id < before);
      const messages = rows.slice(-80).map(message => {
        const unavailable = message.result?.sources?.some(source => !documents.some(document => canRead(document)
          && document.chunks.some(chunk => source.id === "kb-" + chunk.id)));
        return unavailable ? {...message, content: "这条回复查阅的知识资料已更换或不可访问，可继续提问以核对当前内容。",
          result: {mode: message.result?.mode, periods: message.result?.periods}} : message;
      });
      return { ...chat, messages, has_older: rows.length > 80 };
    }
    const { question, clinic_ids } = details?.body as {question: string; clinic_ids?: number[]};
    const selected = clinic_ids && validatedClinics(clinic_ids);
    const allowedClinics = clinics.filter(clinic => !selected || selected.includes(clinic.id));
    const explicitClinics = allowedClinics.filter(clinic => question.includes(clinic.name));
    const time = new Date().toISOString();
    const result: Partial<AdvisorResult> = { mode: "sample" };
    const officeQuestion = /就诊率|取消率|履约|爽约|候诊/.test(question);
    const policyQuestion = /预约金|退款|退还|制度/.test(question);
    const visible = documents.filter(row => canRead(row, selected) && row.chunks.length);
    const matchingTitle = visible.find(row => question.includes(row.title));
    const relevant = visible.find(row => row.category === (policyQuestion ? "RULES" : "METRICS"));
    const doc = matchingTitle ?? ((officeQuestion || policyQuestion) ? relevant : undefined);
    const tools: AdvisorResult["tools"] = [];
    let answer = "### 经营建议\n可以先明确门店、期间和指标，再比较差异。你也可以指定一项费用，或询问现行预约制度。";
    if (doc) {
      const chunk = doc.chunks[0];
      result.sources = [sourceFor(doc, chunk)];
      tools.push({name: "search_knowledge", label: "查询知识库"});
      answer = `### ${chunk.heading || doc.title}\n${chunk.text}`;
    }
    const prior = [...chat.messages].reverse().find(message => message.result?.periods?.length);
    if (identity.capabilities.includes("HQ_OPERATIONS_QUERY") && (/利润|成本|收入|经营情况|经营表现|费用/.test(question)
      || (prior && /哪家|上个?月|比较|对比/.test(question)))) {
      const keys = (explicitClinics.length ? explicitClinics : allowedClinics).map(clinic => clinic.key);
      const report = await prepareReport(question, keys, transport, prior);
      const summary = report.periods[0].summary;
      result.periods = report.periods;
      tools.push({name: "operations", label: "查询期间经营报表"});
      result.tables = [{title: "门店经营明细", columns: ["门店", "营业收入", "耗材成本", "经营费用", "净利润"],
        rows: report.clinics.map(clinic => [clinic.clinic_name, clinic.revenue, clinic.material_cost, clinic.operating_cost, clinic.net_profit])}];
      const format = (value: string) => money.format(Number(value));
      const finance = `### 经营分析\n本期营业收入 ${format(summary.revenue)}，经营费用 ${format(summary.operating_cost)}，净利润 ${format(summary.net_profit)}。`;
      answer = doc ? answer + "\n\n" + finance : finance;
      const percent = Number(question.match(/(\d+(?:\.\d+)?)\s*%/)?.[1]);
      if (percent > 0 && percent <= 100 && /降低|减少|下降/.test(question)) {
        const target = /耗材|材料/.test(question) ? "material_cost" : "operating_cost";
        const cost = Number(summary[target]);
        const profit = Number(summary.net_profit);
        const saving = Math.round(cost * percent) / 100;
        result.scenarios = [{target, change_percent: "-" + percent, baseline_cost: cost.toFixed(2),
          simulated_cost: (cost - saving).toFixed(2), baseline_profit: profit.toFixed(2),
          simulated_profit: (profit + saving).toFixed(2), profit_difference: saving.toFixed(2),
          other_factors: "仅调整所选成本，收入与其他费用保持不变。"}];
        tools.push({name: "cost_scenario", label: "按报表基准测算成本变化"});
      }
    }
    result.tools = tools;
    if (!chat.messages.length) chat.title = question.slice(0, 48);
    chat.messages.push({ id: ++nextMessage, content: question, role: "user", status: "READY", created_at: time });
    chat.updated_at = time;
    const message: AdvisorMessage = { id: ++nextMessage, role: "assistant", content: answer, result, status: "READY", created_at: time };
    details?.onStreamEvent?.({ type: "delta", text: answer });
    chat.messages.push(message);
    return message;
  };
}
