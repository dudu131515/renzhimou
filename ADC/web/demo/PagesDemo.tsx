import { useMemo, useState } from "react";
import { StaffApp } from "../src/StaffApp";
import { ApiTransport } from "../src/shared/ApiTransport";
import { advanceSession, ApiError, captureScope, type request } from "../src/shared/api";
import { jobLabels } from "../src/shared/navigation";
import { createWorkspaceRouter, WorkspaceRuntime } from "../src/shared/WorkspaceRuntime";
import { createSampleWorkspace, sampleRoles, sampleTime } from "./sampleWorkspace";
import { createSampleAdvisor, sampleClinicNumber } from "./sampleAdvisor";
import "./demo-mode.css";

const routes: Record<string, string> = {
  home: "/dashboard", desk: "/schedule/today", "desk/home": "/schedule/today",
  schedule: "/schedule?view=appointments", "desk/calendar": "/schedule?view=appointments",
  "desk/staff": "/schedule?view=shifts", "desk/demands": "/schedule?view=demands", "desk/chairs": "/schedule?view=resources",
  patients: "/patients", "patients/directory": "/patients", "patients/queue": "/clinical", "patients/records": "/clinical/records",
  billing: "/billing", "billing/queue": "/billing", "billing/reconcile": "/billing/reconciliation", "billing/approvals": "/billing/corrections",
  operations: "/operations/report", "operations/overview": "/operations/report", "operations/ai": "/operations/assistant",
  "operations/quarter": "/operations/quarters", "operations/catalog": "/catalog",
  "operations/clinics": "/admin/clinics", "operations/access": "/admin/access",
};
const router = createWorkspaceRouter(() => {
  const hash = window.location.hash.slice(1);
  const [route, search] = hash.split("?", 2);
  if (route.startsWith("/")) return hash;
  const path = routes[route] ?? (route ? "/" + route : "/dashboard");
  return search ? path + (path.includes("?") ? "&" : "?") + search : path;
});
const runtime = { router, sampleTime: Date.parse(sampleTime), clinicNumber: sampleClinicNumber };
const storageKey = "adc:demo-identity";
const sampleJobs = { front: "FRONT_DESK", dentist: "DENTIST", manager: "CLINIC_MANAGER", scheduler: "HEADQUARTERS" } as const;
type SampleJob = keyof typeof sampleJobs;
const choices = Object.keys(sampleJobs) as SampleJob[];

function initialRole(): SampleJob {
  try {
    const stored = sessionStorage.getItem(storageKey);
    if (stored && Object.hasOwn(sampleJobs, stored)) return stored as SampleJob;
    if (stored && stored !== "visitor" && Object.hasOwn(sampleRoles, stored)) {
      return stored.startsWith("dentist") ? "dentist" : "scheduler";
    }
  } catch {
    // The demo can run with browser storage disabled.
  }
  return "front";
}

export function PagesDemo() {
  const [workspace] = useState(createSampleWorkspace);
  const [advisor] = useState(createSampleAdvisor);
  const [role, setRole] = useState<SampleJob | null>(initialRole);
  function switchRole(next: SampleJob | null) {
    advanceSession();
    try {
      if (next) sessionStorage.setItem(storageKey, next);
      else sessionStorage.removeItem(storageKey);
    } catch {
      // Identity can still change in memory.
    }
    setRole(next);
  }
  const transport = useMemo(() => role ? workspace.transport(role) : undefined, [workspace, role]);
  const api = useMemo(() => async <T,>(path: string, details?: Parameters<typeof request>[1]): Promise<T> => {
    details?.signal?.throwIfAborted();
    if (path === "/auth/logout") {
      switchRole(null);
      return undefined as T;
    }
    if (!role || !transport) throw new ApiError(401, {code:"AUTHENTICATION_REQUIRED", message:"请先选择岗位。"});
    const identity = workspace.identity(role);
    if (identity.account_status !== "ACTIVE" || identity.employee_status === "INACTIVE") {
      window.dispatchEvent(new Event("adc:session-expired"));
      throw new ApiError(401, {code:"AUTHENTICATION_REQUIRED", message:"请重新登录。"});
    }
    if (path === "/auth/me") return identity as T;
    const scopeActive = captureScope();
    const result = path.startsWith("/advisor/")
      ? await advisor(path, details, identity, transport) as T
      : await transport<T>(path, details);
    if (!scopeActive()) throw new ApiError(409, {code:"SESSION_CHANGED", message:"工作范围已变更。"});
    return result;
  }, [workspace, advisor, role, transport]);
  const controls = <div className="demo-controls">
    <select aria-label="切换岗位" value={role ?? ""} onChange={event => switchRole(event.target.value as SampleJob)}>
      {choices.map(key => <option key={key} value={key}>{jobLabels[sampleJobs[key]]}</option>)}
    </select>
  </div>;
  const signIn = <><h1>诊所工作台</h1><p className="login-summary">选择岗位进入工作台。</p>
    <div className="demo-signin">{choices.map(key =>
      <button className="button" type="button" key={key} onClick={() => switchRole(key)}>{jobLabels[sampleJobs[key]]}</button>)}</div></>;
  return <WorkspaceRuntime.Provider value={runtime}>
    <ApiTransport.Provider value={api}>
      <StaffApp key={role ?? "signed-out"} sample={{ controls, signIn }} />
    </ApiTransport.Provider>
  </WorkspaceRuntime.Provider>;
}
