import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { DirectoryDialog } from "../admin/DirectoryUI";
import { useApiRequest } from "../../shared/ApiTransport";
import { Icon } from "../../shared/Icons";
import "./knowledge.css";

const endpoint = "/advisor/knowledge/documents";
const categories = {
  RULES: "业务规则", MANAGEMENT: "经营管理制度", WORKFLOW: "业务操作流程",
  METRICS: "经营指标定义", REFERENCE: "培训与参考资料", OTHER: "其他",
} as const;
const statuses = {
  PENDING: "待处理", PROCESSING: "解析中", READY: "已入库", FAILED: "解析失败", DISABLED: "已停用",
} as const;
const stats = [
  ["total", "文件总数", "catalog"],
  ["ready", "已入库文件", "check"],
  ["processing", "正在处理", "clock"],
  ["failed", "解析失败", "activity"],
] as const;
const timestamp = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Shanghai",
});

type KnowledgeStatus = keyof typeof statuses;
export type KnowledgeDocument = {
  id: string; document_group: string; version: number; title: string; filename: string;
  category: keyof typeof categories; clinic_ids: number[]; version_note: string; size: number;
  status: KnowledgeStatus; progress: number; error: string; chunk_count: number;
  is_current: boolean; created_at: string; changed_at: string;
};
export type KnowledgeChunk = {
  id: number; text: string; heading: string; location_kind: string; location_number: number | null;
};
type Detail = KnowledgeDocument & { chunks: KnowledgeChunk[]; chunk_page: number; chunk_page_size: number };
type Overview = {
  documents: KnowledgeDocument[]; clinic_options: { id: number; name: string }[];
  can_share_all: boolean; overview: Record<(typeof stats)[number][0], number>; page: number; page_size: number;
};
type Upload = { id: number; file: File; title: string; progress: number; complete?: boolean; fault?: string };

function message(error: unknown) {
  return error instanceof Error ? error.message : "暂时无法办理，请刷新后重试。";
}

function sizeLabel(size: number) {
  return size >= 1024 * 1024 ? (size / (1024 * 1024)).toFixed(1) + " MB" : Math.max(1, Math.round(size / 1024)) + " KB";
}

export function knowledgeLocation(kind: string, number: number | null, heading: string) {
  const position = number == null ? "" : kind === "slide" ? "幻灯片 " + number : "第 " + number + " 页";
  return [position, heading].filter(Boolean).join(" · ");
}

function Status({ document }: { document: KnowledgeDocument }) {
  return <span className={"knowledge-status knowledge-status-" + document.status.toLowerCase()}>{statuses[document.status]}
    {document.status === "PROCESSING" && " " + document.progress + "%"}
  </span>;
}

function MetadataFields({ library, document }: { library: Overview; document?: KnowledgeDocument }) {
  return <div className="knowledge-fields">
    <label>知识分类<select name="category" defaultValue={document?.category ?? "RULES"}>
      {Object.entries(categories).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
    </select></label>
    <label>版本说明<input name="version_note" maxLength={500} defaultValue={document?.version_note ?? ""} placeholder="填写本次变更内容（可选）" /></label>
    <fieldset><legend>适用范围</legend>
      {library.can_share_all && <p className="muted">不勾选门店时，全部诊所共享。</p>}
      <div className="knowledge-clinics">
        {library.clinic_options.map(clinic => <label key={clinic.id}>
          <input type="checkbox" name="clinic" value={clinic.id} defaultChecked={document?.clinic_ids.includes(clinic.id) ?? false} />
          {clinic.name}
        </label>)}
      </div>
    </fieldset>
  </div>;
}

function readMetadata(form: HTMLFormElement) {
  const data = new FormData(form);
  return {
    category: String(data.get("category")), version_note: String(data.get("version_note") ?? ""),
    clinic_ids: data.getAll("clinic").map(Number),
  };
}

function KnowledgeDetails({ document, library, onClose, onChange, onVersion }: {
  document: KnowledgeDocument; library: Overview; onClose: () => void;
  onChange: () => void; onVersion: (document: KnowledgeDocument) => void;
}) {
  const request = useApiRequest();
  const [detail, setDetail] = useState<Detail>();
  const [page, setPage] = useState(1);
  const [mode, setMode] = useState<"view" | "edit" | "delete">("view");
  const [busy, setBusy] = useState(false);
  const [fault, setFault] = useState("");
  const path = endpoint + "/" + document.id;
  useEffect(() => {
    const controller = new AbortController();
    request<Detail>(path + "?page=" + page, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setDetail(result);
    }).catch(error => {
      if (!controller.signal.aborted) setFault(message(error));
    });
    return () => controller.abort();
  }, [path, page, request, document.changed_at]);
  const record = detail ?? document;
  const queued = record.status === "PENDING" || record.status === "PROCESSING";

  async function modify(action: "reparse" | "disable" | "delete" | "edit", event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (busy) return;
    setBusy(true);
    setFault("");
    const form = event?.currentTarget;
    try {
      if (action === "delete") {
        await request(path, { method: "DELETE" });
        onClose();
      } else if (action === "edit" && form) {
        const title = new FormData(form).get("title");
        await request(path, { method: "PATCH", body: { title, ...readMetadata(form) } });
        setMode("view");
      } else {
        await request(path + "/" + action, { method: "POST" });
      }
      onChange();
    } catch (error) {
      setFault(message(error));
    } finally {
      setBusy(false);
    }
  }

  return <DirectoryDialog title={record.title} onClose={onClose} disabled={busy} wide>
    <p className="muted">{record.filename} · V{record.version} · {categories[record.category]} · {sizeLabel(record.size)}</p>
    <div className="knowledge-detail-tools">
      <Status document={record} />
      <button className="button" disabled={queued || busy} onClick={() => setMode("edit")}>编辑属性</button>
      <button className="button" disabled={queued || busy} onClick={() => onVersion(record)}>更新版本</button>
      <button className="button" disabled={queued || busy} onClick={() => void modify("reparse")}>重新解析</button>
      {record.status !== "DISABLED" && <button className="button" disabled={busy} onClick={() => void modify("disable")}>停用文件</button>}
      <button className="button" disabled={queued || busy} onClick={() => setMode("delete")}>删除文件</button>
    </div>
    {record.version_note && <p>{record.version_note}</p>}
    {queued && <progress aria-label="解析进度" value={record.progress} max={100} />}
    {record.error && <p className="knowledge-error">{record.error}</p>}
    {fault && <p className="knowledge-error" role="alert">{fault}</p>}
    {mode === "delete" && <div className="knowledge-confirm">
      <p>删除后将移除这个版本的原文件、文本及索引。</p>
      <button className="button" disabled={busy} onClick={() => setMode("view")}>取消</button>
      <button className="button primary" disabled={busy} onClick={() => void modify("delete")}>确认删除</button>
    </div>}
    {mode === "edit" && <form onSubmit={event => void modify("edit", event)}>
      <label>文件名称<input name="title" required maxLength={180} defaultValue={record.title} /></label>
      <MetadataFields library={library} document={record} />
      <button className="button primary" disabled={busy}>保存属性</button>
    </form>}
    <h3>提取文本</h3>
    {!detail ? <p role="status">正在读取文件详情…</p> : !detail.chunks.length ? <p className="muted">暂无提取文本。</p> :
      <div className="knowledge-excerpts">{detail.chunks.map(chunk => <article key={chunk.id}>
        <strong>{knowledgeLocation(chunk.location_kind, chunk.location_number, chunk.heading) || "文本片段 " + chunk.id}</strong>
        <p>{chunk.text}</p>
      </article>)}</div>}
    {detail && detail.chunk_count > detail.chunk_page_size && <div className="knowledge-pager">
      <button className="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button>
      <span>{page} / {Math.ceil(detail.chunk_count / detail.chunk_page_size)}</span>
      <button className="button" disabled={page * detail.chunk_page_size >= detail.chunk_count} onClick={() => setPage(page + 1)}>下一页</button>
    </div>}
  </DirectoryDialog>;
}

export function KnowledgePage() {
  const request = useApiRequest();
  const [library, setLibrary] = useState<Overview>();
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [detailId, setDetailId] = useState("");
  const [files, setFiles] = useState<Upload[]>([]);
  const [version, setVersion] = useState<KnowledgeDocument>();
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState("");
  const [fault, setFault] = useState("");
  const [dragging, setDragging] = useState(false);
  const nextFile = useRef(0);
  const picker = useRef<HTMLInputElement>(null);
  const uploader = useRef<HTMLDivElement>(null);
  const activeUpload = useRef<AbortController | undefined>(undefined);
  const update = () => setRefresh(value => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    request<Overview>(endpoint + "?page=" + page, { signal: controller.signal }).then(result => {
      if (!controller.signal.aborted) setLibrary(result);
    }).catch(error => {
      if (!controller.signal.aborted) {
        setLibrary(undefined);
        setFault(message(error));
      }
    });
    return () => controller.abort();
  }, [page, refresh, request]);
  const processing = library?.overview.processing ?? 0;
  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(() => setRefresh(value => value + 1), 1500);
    return () => window.clearInterval(timer);
  }, [processing]);
  useEffect(() => () => activeUpload.current?.abort(), []);

  function add(incoming: File[]) {
    if (uploading) return;
    setNotice("");
    setFault("");
    const selected = version ? incoming.slice(0, 1) : incoming;
    const items = selected.map(file => ({
      id: ++nextFile.current, file, title: file.name.replace(/\.[^.]+$/, "").slice(0, 180), progress: 0,
    }));
    setFiles(current => (version ? items : [...current, ...items]).slice(0, 20));
  }

  function updateFile(id: number, patch: Partial<Upload>) {
    setFiles(current => current.map(item => item.id === id ? { ...item, ...patch } : item));
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!library || uploading || !files.some(item => !item.complete)) return;
    const metadata = readMetadata(event.currentTarget);
    if (!library.can_share_all && !metadata.clinic_ids.length) {
      setFault("请选择至少一个适用门店。");
      return;
    }
    const controller = new AbortController();
    activeUpload.current = controller;
    setUploading(true);
    setFault("");
    setNotice("");
    let accepted = 0;
    for (const item of files.filter(file => !file.complete)) {
      if (controller.signal.aborted) break;
      const body = new FormData();
      body.set("title", item.title);
      body.set("file", item.file);
      body.set("category", metadata.category);
      body.set("clinic_ids", JSON.stringify(metadata.clinic_ids));
      body.set("version_note", metadata.version_note);
      try {
        await request<KnowledgeDocument>(version ? endpoint + "/" + version.id + "/versions" : endpoint, {
          method: "POST", body, signal: controller.signal,
          onUploadProgress: percent => updateFile(item.id, { progress: percent, fault: undefined }),
        });
        accepted += 1;
        updateFile(item.id, { complete: true, progress: 100 });
      } catch (error) {
        if (!controller.signal.aborted) updateFile(item.id, { fault: message(error) });
      }
    }
    if (controller.signal.aborted) return;
    activeUpload.current = undefined;
    setUploading(false);
    if (accepted) {
      setPage(1);
      update();
      setNotice("已接收 " + accepted + " 份文件，可在列表查看解析进度。");
    }
  }

  const detail = library?.documents.find(row => row.id === detailId);
  const clinics = (ids: number[]) => ids.length ? ids.map(id => library?.clinic_options.find(row => row.id === id)?.name ?? "门店 " + id).join("、") : "全部诊所";

  return <section className="knowledge-page" aria-label="知识库管理">
    <header className="knowledge-heading"><div className="knowledge-icon"><Icon name="catalog" size={25} /></div>
      <div><h2>知识库管理</h2><p>维护经营顾问引用的制度、流程和统计口径。</p></div>
      <button className="button" onClick={update}><Icon name="refresh" size={15} /> 刷新</button>
    </header>
    <div className="knowledge-overview">
      {stats.map(([id, label, icon]) => <div className="knowledge-card" key={id}>
        <span><Icon name={icon} size={17} />{label}</span><strong>{library?.overview[id] ?? "—"}</strong>
      </div>)}
    </div>
    {fault && <p role="alert" className="knowledge-error">{fault}</p>}
    {notice && <p role="status">{notice}</p>}
    {library && <div className="knowledge-card knowledge-upload" ref={uploader}>
      <h3>{version ? "上传新版本 · " + version.title : "上传知识文件"}</h3>
      <div className={"knowledge-drop" + (dragging ? " knowledge-drop-active" : "")}
        onDragOver={event => { event.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={event => { event.preventDefault(); setDragging(false); add(Array.from(event.dataTransfer.files)); }}>
        <span className="knowledge-icon"><Icon name="layers" size={22} /></span>
        <strong>将文件拖到这里</strong>
        <small>PDF、DOCX、PPTX、TXT、MD · 单个文件不超过 12 MB</small>
        <small>请上传不含患者个人资料的经营文件。</small>
        <input type="file" hidden ref={picker} multiple={!version} accept=".pdf,.docx,.pptx,.txt,.md"
          onChange={event => { add(Array.from(event.target.files ?? [])); event.target.value = ""; }} />
        <button className="button" disabled={uploading} onClick={() => picker.current?.click()}>选择文件</button>
      </div>
      {(files.length > 0 || version) && <form onSubmit={event => void upload(event)} key={version?.id ?? "uploads"}>
        {files.map(item => <div className="knowledge-file" key={item.id}>
          <div><label>文件名称<input value={item.title} maxLength={180} disabled={uploading || item.complete}
            onChange={event => updateFile(item.id, { title: event.target.value })} /></label>
            <small>{item.file.name} · {sizeLabel(item.file.size)}</small></div>
          {(uploading || item.complete) && <progress value={item.progress} max={100} aria-label={"上传进度 " + item.file.name} />}
          {item.complete ? <span>已上传</span> : <button type="button" className="button" disabled={uploading}
            onClick={() => setFiles(current => current.filter(file => file.id !== item.id))}>移除</button>}
          {item.fault && <p className="knowledge-error" role="alert">{item.fault}</p>}
        </div>)}
        <MetadataFields library={library} document={version} />
        <div className="knowledge-detail-tools">
          <button className="button primary" disabled={uploading || !files.some(item => !item.complete)}>
            {uploading ? "正在上传…" : "上传并解析"}
          </button>
          {version && <button className="button" type="button" disabled={uploading}
            onClick={() => { setVersion(undefined); setFiles([]); }}>取消版本更新</button>}
        </div>
      </form>}
    </div>}
    <section className="knowledge-card knowledge-library" aria-label="文件列表">
      <h3>知识文件</h3>
      {!library ? !fault && <p role="status">正在加载知识库…</p> : library.documents.length === 0
        ? <p className="muted">暂无文件。上传经营制度或操作手册后可在这里维护。</p>
        : <div className="knowledge-table-wrap"><table className="data-table">
          <thead><tr>{["文件名称", "分类", "适用范围", "版本", "大小", "上传时间", "解析状态", "操作"].map(label => <th key={label}>{label}</th>)}</tr></thead>
          <tbody>{library.documents.map(document => <tr key={document.id}>
            <td><strong>{document.title}</strong><small>{document.filename}</small></td><td>{categories[document.category]}</td>
            <td>{clinics(document.clinic_ids)}</td><td>V{document.version}</td><td>{sizeLabel(document.size)}</td>
            <td>{timestamp.format(new Date(document.created_at))}</td><td><Status document={document} /></td>
            <td><button className="button" onClick={() => setDetailId(document.id)}>查看详情</button></td>
          </tr>)}</tbody>
        </table></div>}
      {library && (page > 1 || library.overview.total > library.page_size) && <div className="knowledge-pager">
        <button className="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</button>
        <span>第 {page} 页</span>
        <button className="button" disabled={page * library.page_size >= library.overview.total} onClick={() => setPage(page + 1)}>下一页</button>
      </div>}
    </section>
    {detail && library && <KnowledgeDetails key={detail.id} document={detail} library={library} onClose={() => setDetailId("")} onChange={update}
      onVersion={target => {
        setVersion(target); setFiles([]); setDetailId("");
        uploader.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      }} />}
  </section>;
}
