import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useApiRequest } from "../../shared/ApiTransport";
import { Icon } from "../../shared/Icons";
import { canManageKnowledge, type StaffIdentity } from "../../shared/navigation";
import { useWorkspaceRuntime } from "../../shared/WorkspaceRuntime";
import { DirectoryDialog } from "../admin/DirectoryUI";
import { knowledgeLocation } from "./KnowledgePage";
import "./advisor.css";

const path = "/advisor/conversations";
const dateLabel = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeZone: "Asia/Shanghai" });
const yuan = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", minimumFractionDigits: 2 });
const moneyColumns = [
  ["revenue", "营业收入"], ["material_cost", "耗材成本"], ["operating_cost", "经营费用"], ["net_profit", "净利润"],
] as const;

const starters = [
  "为什么这个月净利润有变化？",
  "如果材料成本下降 10%，利润会怎样？",
  "我们现在的预约金制度合理吗？",
];
const localStarters = [
  "怎么理解实际就诊率和取消率？",
  "怎样减少候诊和预约爽约？",
  "预约金退还的条件有哪些？",
];

export type AdvisorConversation = { id: string; title: string; created_at: string; updated_at: string };
type Source = {
  id: string; title: string; summary: string; reference?: string; filename?: string; version?: string;
  heading?: string; location_kind?: string; location_number?: number | null;
};
type Finance = Record<(typeof moneyColumns)[number][0], string>;
type Period = { source_id: string; date_from: string; date_to: string; reference: string; summary: Finance };
type Scenario = {
  category?: string; target: string; change_percent: string; baseline_cost: string; simulated_cost: string;
  baseline_profit: string; simulated_profit: string; profit_difference: string; other_factors: string;
};
type Summary = {
  id: string; title: string; date_from: string; date_to: string; clinics: string[];
  appointments?: { total_appointments: number; attended: number; patient_cancelled: number; no_show: number; unprocessed: number };
  workload?: { total_minutes: string; total_hours: string };
};
type Tool = { name: string; label: string };
export type AdvisorResult = {
  mode: "advisor" | "degraded" | "sample"; tools: Tool[]; sources: Source[]; periods: Period[];
  tables: { title: string; columns: string[]; rows: (string | number | null)[][] }[];
  scenarios: Scenario[]; summaries: Summary[]; as_of: string;
};
export type AdvisorMessage = {
  id: number; role: "user" | "assistant"; content: string; status: "PENDING" | "READY" | "FAILED";
  result?: Partial<AdvisorResult>; created_at: string;
};
type ConversationDetail = AdvisorConversation & { messages: AdvisorMessage[]; has_older: boolean };
type List = { conversations: AdvisorConversation[]; has_more: boolean };
type Report = { date_from: string; date_to: string; original_as_of: string; as_of: string; snapshot_refreshed: boolean;
  operations: Finance; clinics: (Finance & { clinic_id: string; clinic_name: string })[] };
type DialogState = { title: string; source?: Source; report?: Report; fault?: string };
type Event = { type: string; text?: string; name?: string; label?: string };

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "暂时无法处理，请刷新后重试。";
}

function MoneyCard({ data }: { data: Finance }) {
  return <dl className="advisor-metrics">{moneyColumns.map(([key, label]) => <div key={key}>
    <dt>{label}</dt><dd>{yuan.format(Number(data[key]))}</dd>
  </div>)}</dl>;
}

function AnswerData({ result, openSource, openReport }: {
  result: Partial<AdvisorResult>; openSource: (source: Source) => void; openReport: (reference: string) => void;
}) {
  const periods = result.periods ?? [];
  const maximum = Math.max(1, ...periods.map(period => Math.abs(Number(period.summary.net_profit))));
  return <div className="advisor-data">
    {result.tools && result.tools.length > 0 && <details className="advisor-tool-log">
      <summary>已执行 {result.tools.length} 项查询</summary>
      <ul>{result.tools.map((tool, index) => <li key={tool.name + index}><Icon name="check" size={14} />{tool.label}</li>)}</ul>
    </details>}
    {periods.length > 1 && <figure className="advisor-profit-bars">
      <figcaption>各查询期间的净利润</figcaption>
      {periods.map(period => <div key={period.source_id}>
        <span>{period.date_from} 至 {period.date_to}</span>
        <div title={yuan.format(Number(period.summary.net_profit))}>
          <div className={Number(period.summary.net_profit) < 0 ? "advisor-bar-loss" : "advisor-bar-profit"}
            style={{ width: Math.abs(Number(period.summary.net_profit)) / maximum * 100 + "%" }} />
        </div>
        <strong>{yuan.format(Number(period.summary.net_profit))}</strong>
      </div>)}
    </figure>}
    {periods.map(period => <section key={period.source_id} className="advisor-evidence-card">
      <div className="advisor-evidence-heading">
        <strong>{period.date_from} 至 {period.date_to}</strong>
        <button className="button" onClick={() => openReport(period.reference)}>查看原报表</button>
      </div>
      <MoneyCard data={period.summary} />
    </section>)}
    {result.summaries?.map(summary => <section key={summary.id} className="advisor-evidence-card">
      <strong>{summary.title} · {summary.clinics.join("、")}</strong>
      <p>{summary.date_from} 至 {summary.date_to}</p>
      {summary.appointments && <p>预约 {summary.appointments.total_appointments} · 接诊 {summary.appointments.attended} · 患者取消 {summary.appointments.patient_cancelled} · 爽约 {summary.appointments.no_show}</p>}
      {summary.workload && <p>实际工作 {summary.workload.total_hours} 小时</p>}
    </section>)}
    {result.scenarios?.map((scenario, index) => <section className="advisor-evidence-card advisor-scenario" key={index}>
      <strong>情景测算 · {scenario.category || (scenario.target === "material_cost" ? "耗材成本" : "经营费用")} {scenario.change_percent}%</strong>
      <p>{scenario.other_factors}</p>
      <dl className="advisor-metrics">
        <div><dt>基准利润</dt><dd>{yuan.format(Number(scenario.baseline_profit))}</dd></div>
        <div><dt>模拟利润</dt><dd>{yuan.format(Number(scenario.simulated_profit))}</dd></div>
        <div><dt>利润差额</dt><dd>{yuan.format(Number(scenario.profit_difference))}</dd></div>
      </dl>
    </section>)}
    {result.tables?.map(table => <details className="advisor-table" key={table.title}>
      <summary>{table.title}</summary>
      <div className="knowledge-table-wrap"><table className="data-table">
        <thead><tr>{table.columns.map((column, i) => <th key={i}>{column}</th>)}</tr></thead>
        <tbody>{table.rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell ?? "—"}</td>)}</tr>)}</tbody>
      </table></div>
    </details>)}
    {result.sources && result.sources.length > 0 && <div className="advisor-source-list" aria-label="引用来源">
      <strong>引用来源</strong>
      {result.sources.map(source => <button className="button" key={source.id} onClick={() => openSource(source)}>
        <Icon name="catalog" size={15} />{source.filename || source.title}
        {source.location_number != null && " · " + knowledgeLocation(source.location_kind ?? "", source.location_number, "")}
      </button>)}
    </div>}
  </div>;
}

const markdownOptions = {
  remarkPlugins: [remarkGfm], skipHtml: true, disallowedElements: ["img"],
  components: { a: ({ children }: { children?: React.ReactNode }) => <span>{children}</span> },
};

export function AdvisorPage({ identity, clinicId, open }: { identity: StaffIdentity; clinicId: string; open: (path: string) => void }) {
  const request = useApiRequest();
  const { clinicNumber } = useWorkspaceRuntime();
  const [conversations, setConversations] = useState<AdvisorConversation[]>([]);
  const [more, setMore] = useState(false);
  const [listPage, setListPage] = useState(1);
  const [current, setCurrent] = useState<AdvisorConversation>();
  const [messages, setMessages] = useState<AdvisorMessage[]>([]);
  const [older, setOlder] = useState(false);
  const [question, setQuestion] = useState("");
  const [draft, setDraft] = useState("");
  const [tool, setTool] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [fault, setFault] = useState("");
  const [dialog, setDialog] = useState<DialogState>();
  const [deleting, setDeleting] = useState<AdvisorConversation>();
  const [historyOpen, setHistoryOpen] = useState(true);
  const pending = useRef<AbortController | undefined>(undefined);
  const reading = useRef<AbortController | undefined>(undefined);
  const readingSource = useRef<AbortController | undefined>(undefined);
  const input = useRef<HTMLTextAreaElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const reportAccess = identity.capabilities.includes("HQ_OPERATIONS_QUERY");

  async function loadList(page = 1, signal?: AbortSignal) {
    try {
      const result = await request<List>(path + "?page=" + page, { signal });
      if (signal?.aborted) return;
      setConversations(previous => page === 1 ? result.conversations : [...previous, ...result.conversations]);
      setMore(result.has_more); setListPage(page);
    } catch (error) {
      if (!signal?.aborted) setFault(errorText(error));
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void loadList(1, controller.signal);
    return () => {
      controller.abort(); pending.current?.abort(); reading.current?.abort(); readingSource.current?.abort();
    };
  }, [request]);
  useEffect(() => { bottom.current?.scrollIntoView?.({ block: "nearest" }); }, [messages.length, busy, draft.length > 0, tool]);

  async function loadConversation(record: AdvisorConversation, before?: number) {
    if (pending.current) return;
    reading.current?.abort();
    const controller = new AbortController();
    reading.current = controller;
    setLoading(true); setFault("");
    if (!before) {
      setCurrent(record); setMessages([]); setOlder(false); setQuestion(""); setDraft("");
    }
    try {
      const detail = await request<ConversationDetail>(path + "/" + record.id + (before ? "?before=" + before : ""), { signal: controller.signal });
      if (controller.signal.aborted) return;
      setCurrent(detail);
      setMessages(existing => before ? [...detail.messages, ...existing] : detail.messages);
      setOlder(detail.has_older);
    } catch (error) {
      if (!controller.signal.aborted) setFault(errorText(error));
    } finally {
      if (reading.current === controller) { reading.current = undefined; setLoading(false); }
    }
  }

  async function createConversation(signal?: AbortSignal) {
    const record = await request<AdvisorConversation>(path, { method: "POST", signal });
    setConversations(previous => [record, ...previous.filter(item => item.id !== record.id)]);
    setCurrent(record); setMessages([]); setOlder(false);
    return record;
  }

  async function startConversation() {
    if (pending.current || loading) return;
    setLoading(true); setFault(""); setQuestion(""); setDraft("");
    try { await createConversation(); input.current?.focus(); }
    catch (error) { setFault(errorText(error)); }
    finally { setLoading(false); }
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = question.trim();
    if (!text || pending.current || loading) return;
    const controller = new AbortController();
    pending.current = controller;
    setFault(""); setBusy(true); setTool(""); setDraft(""); setQuestion("");
    let record = current;
    try {
      record ??= await createConversation(controller.signal);
      setMessages(previous => [...previous, {
        id: -Date.now(), role: "user", content: text, status: "READY", created_at: new Date().toISOString(),
      }]);
      const body = { question: text, turn_id: crypto.randomUUID(), ...(clinicId ? { clinic_ids: [clinicNumber(clinicId)] } : {}) };
      const answer = await request<AdvisorMessage>(path + "/" + record.id + "/turns", {
        method: "POST", signal: controller.signal, body, onStreamEvent: event => {
          if (controller.signal.aborted) return;
          const update = event as Event;
          if (update.type === "delta") setDraft(value => value + (update.text ?? ""));
          if (update.type === "reset") setDraft("");
          if (update.type === "tool") setTool(update.label ?? "");
        },
      });
      if (!controller.signal.aborted) {
        setMessages(previous => [...previous, answer]); setDraft("");
        void loadList();
      }
    } catch (error) {
      if (!controller.signal.aborted) { setFault(errorText(error)); if (!record) setQuestion(text); }
    } finally {
      if (pending.current === controller) {
        pending.current = undefined; setBusy(false); setDraft(""); setTool(""); input.current?.focus();
      }
    }
  }

  async function removeConversation(record: AdvisorConversation) {
    try {
      await request(path + "/" + record.id, { method: "DELETE" });
      if (current?.id === record.id) { setCurrent(undefined); setMessages([]); setOlder(false); }
      setConversations(previous => previous.filter(row => row.id !== record.id));
      setDeleting(undefined);
    } catch (error) { setFault(errorText(error)); setDeleting(undefined); }
  }

  function openSource(source: Source) {
    readingSource.current?.abort();
    if (!source.reference || !/^\/advisor\/knowledge\/chunks\/\d+$/.test(source.reference)) {
      setDialog({ title: source.title, source });
      return;
    }
    const controller = new AbortController();
    readingSource.current = controller;
    setDialog({ title: source.title });
    request<Source>(source.reference, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setDialog({ title: result.title, source: result });
    }).catch(error => {
      if (!controller.signal.aborted) setDialog({ title: source.title, fault: errorText(error) });
    });
  }

  function openReport(reference: string) {
    readingSource.current?.abort();
    const controller = new AbortController();
    readingSource.current = controller;
    const title = "顾问引用的原报表";
    setDialog({ title });
    request<Report>("/reports/operations/assistant/report?" + new URLSearchParams({ reference }), { signal: controller.signal })
      .then(report => { if (!controller.signal.aborted) setDialog({ title, report }); })
      .catch(error => { if (!controller.signal.aborted) setDialog({ title, fault: errorText(error) }); });
  }

  return <section className={"advisor-workspace" + (!historyOpen ? " advisor-history-hidden" : "")} aria-label="智能经营顾问">
    {historyOpen && <aside className="advisor-history" aria-label="历史对话">
      <button className="button primary" disabled={busy || loading} onClick={() => void startConversation()}>＋ 新建对话</button>
      <h3>历史对话</h3>
      {!conversations.length && <p className="muted">还没有对话。</p>}
      <ul>{conversations.map(record => <li key={record.id} className={record.id === current?.id ? "advisor-active" : ""}>
        <button className="advisor-history-item" disabled={busy || loading} onClick={() => void loadConversation(record)}>
          <strong>{record.title}</strong><small>{dateLabel.format(new Date(record.updated_at))}</small>
        </button>
        <button className="advisor-delete" disabled={busy} aria-label={"删除对话 " + record.title} onClick={() => setDeleting(record)}><Icon name="close" size={14}/></button>
      </li>)}</ul>
      {more && <button className="button" onClick={() => void loadList(listPage + 1)}>加载更多</button>}
    </aside>}
    <div className="advisor-chat">
      <header className="advisor-heading">
        <button className="button advisor-history-toggle" aria-label={historyOpen ? "收起历史对话" : "展开历史对话"}
          onClick={() => setHistoryOpen(value => !value)}><Icon name="menu" size={17} /></button>
        <div className="knowledge-icon"><Icon name="activity" size={23}/></div>
        <div><h2>智能经营顾问</h2><p>{clinicId ? identity.clinics.find(clinic => clinic.clinic_id === clinicId)?.name : "按当前授权范围分析"}</p></div>
        {canManageKnowledge(identity) && <button className="button" onClick={() => open("/operations/knowledge")}>知识库管理</button>}
      </header>
      <div className="advisor-thread">
        {older && current && <button className="button" onClick={() => void loadConversation(current, messages[0]?.id)}>加载之前的消息</button>}
        {loading && <p role="status">正在读取对话…</p>}
        {!messages.length && !loading && <div className="advisor-empty">
          <h3>今天想了解什么？</h3>
          <div>{(reportAccess ? starters : localStarters).map(prompt =>
            <button className="button" key={prompt} onClick={() => { setQuestion(prompt); input.current?.focus(); }}>{prompt}</button>)}</div>
        </div>}
        {messages.map(item => <article key={item.id} className={"advisor-message advisor-" + item.role}>
          {item.role === "user" ? <p>{item.content}</p> : <>
            <div className="advisor-author"><Icon name="activity" size={17} />经营顾问
              {item.result?.mode === "advisor" && <small>DeepSeek 生成</small>}
            </div>
            <div className="advisor-markdown"><Markdown {...markdownOptions}>{item.content || "等待回复"}</Markdown></div>
            {item.result && <AnswerData result={item.result} openSource={openSource} openReport={openReport} />}
          </>}
        </article>)}
        {busy && <article className="advisor-message advisor-assistant">
          <div className="advisor-author"><Icon name="activity" size={17} />经营顾问</div>
          {draft ? <div className="advisor-markdown"><Markdown {...markdownOptions}>{draft}</Markdown></div> :
            <p role="status">{tool ? "正在" + tool + "…" : "正在生成回复…"}</p>}
        </article>}
        <div ref={bottom} />
      </div>
      {fault && <div className="advisor-fault" role="alert">{fault}{current && !busy && <button className="button" onClick={() => void loadConversation(current)}>刷新对话</button>}</div>}
      <form className="advisor-form" onSubmit={event => void send(event)}>
        <label htmlFor="advisor-question">经营问题</label>
        <textarea id="advisor-question" ref={input} maxLength={1600} value={question} onChange={event => setQuestion(event.target.value)}
          placeholder="问经营指标、门店差异或业务制度…" />
        <button className="button primary" disabled={busy || loading || !question.trim()}>发送 <Icon name="arrow" size={16}/></button>
      </form>
    </div>
    {dialog && <DirectoryDialog title={dialog.title} wide onClose={() => { readingSource.current?.abort(); setDialog(undefined); }}>
      {dialog.fault && <p role="alert">{dialog.fault}</p>}
      {!dialog.source && !dialog.report && !dialog.fault && <p role="status">正在查询来源…</p>}
      {dialog.source && <div className="advisor-source-details">
        <p>{[dialog.source.filename, dialog.source.version,
          knowledgeLocation(dialog.source.location_kind ?? "", dialog.source.location_number ?? null, dialog.source.heading ?? "")].filter(Boolean).join(" · ")}</p>
        <p>{dialog.source.summary}</p>
      </div>}
      {dialog.report && <>
        <p>{dialog.report.date_from} 至 {dialog.report.date_to}</p>
        {dialog.report.snapshot_refreshed && <p className="muted">原查询快照已过期，已按相同筛选重新查询。</p>}
        <MoneyCard data={dialog.report.operations} />
        <div className="knowledge-table-wrap"><table className="data-table">
          <thead><tr><th>门店</th>{moneyColumns.map(([key, label]) => <th key={key}>{label}</th>)}</tr></thead>
          <tbody>{dialog.report.clinics.map(row => <tr key={row.clinic_id}><td>{row.clinic_name}</td>
            {moneyColumns.map(([key]) => <td key={key}>{yuan.format(Number(row[key]))}</td>)}</tr>)}</tbody>
        </table></div>
      </>}
    </DirectoryDialog>}
    {deleting && <DirectoryDialog title="删除对话" onClose={() => setDeleting(undefined)}>
      <p>删除「{deleting.title}」及其中的消息？</p>
      <button className="button primary" onClick={() => void removeConversation(deleting)}>确认删除</button>
    </DirectoryDialog>}
  </section>;
}
