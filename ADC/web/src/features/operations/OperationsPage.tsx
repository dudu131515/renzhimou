import { lazy, Suspense, useEffect, useState } from "react";
import { WorkArea } from "../../shared/AppShell";
import { canManageKnowledge, canUseAdvisor, hasRole, performanceRoles } from "../../shared/navigation";
import { ClinicComparison } from "./ClinicComparison";
import { ExpensesPage } from "./ExpensesPage";
import { OperationsReport } from "./OperationsReport";
import { QuarterReview } from "./QuarterReview";
import { KnowledgePage } from "./KnowledgePage";
import "./operations.css";

const AdvisorPage = lazy(() => import("./AdvisorPage").then(module => ({ default: module.AdvisorPage })));

export function OperationsPage({ identity, clinicId, path, open, showTabs = true }: WorkArea & {showTabs?: boolean}) {
  const canReport = hasRole(identity, ["HQ_OPERATIONS_QUERY"], clinicId);
  const canQuarter = hasRole(identity, performanceRoles, clinicId);
  const canManageClinic = hasRole(identity, ["CLINIC_MANAGER"], clinicId);
  const canExpense = canManageClinic || canQuarter;
  const manageKnowledge = canManageKnowledge(identity);
  const initial = canReport ? "report" : canManageClinic ? "expenses" : canQuarter ? "quarters" : "advisor";
  const active = path.split("/")[2] || initial;
  const [reportNavigation, setReportNavigation] = useState(0);
  const [visitedReport, setVisitedReport] = useState(active === "report");
  useEffect(() => {
    if (active === "report") setVisitedReport(true);
  }, [active]);
  const sections = [
    { id: "report", label: "经营总览", enabled: canReport },
    { id: "compare", label: "门店对比", enabled: canReport },
    { id: "assistant", label: "经营智能助手", enabled: canReport },
    { id: "advisor", label: "智能经营顾问", enabled: canUseAdvisor(identity) },
    { id: "knowledge", label: "知识库管理", enabled: manageKnowledge },
    { id: "expenses", label: "费用管理", enabled: canExpense },
    { id: "quarters", label: "绩效管理", enabled: canQuarter },
  ];
  const selected = sections.find(section => section.id === active && section.enabled);
  return <div className="operations-sections">
    <h1>经营与绩效</h1>
    {showTabs && <div className="schedule-tabs" aria-label="经营页面">
      {sections.filter(section => section.enabled).map(section => <button className="button" key={section.id}
        aria-pressed={active === section.id} onClick={() => {
          if (section.id === "report") setVisitedReport(true);
          open("/operations/" + section.id);
        }}>{section.label}</button>)}
    </div>}
    {(visitedReport || active === "report") && canReport && <div hidden={active !== "report"}>
      <OperationsReport key={reportNavigation} identity={identity} clinicId={clinicId} inlineAssistantActive={active !== "assistant"}
        open={target => { setVisitedReport(true); open(target); }} />
    </div>}
    {selected?.id === "compare" && <ClinicComparison identity={identity} open={target=>{
      setReportNavigation(value=>value+1);
      open(target);
    }} />}
    {selected?.id === "assistant" && <OperationsReport identity={identity} clinicId={clinicId} open={open} assistantWorkspace/>}
    {selected?.id === "advisor" && <Suspense fallback={<p role="status">正在打开智能经营顾问…</p>}>
      <AdvisorPage key={identity.account_id + ":" + clinicId} identity={identity} clinicId={clinicId} open={open} />
    </Suspense>}
    {selected?.id === "knowledge" && <KnowledgePage key={identity.account_id} />}
    {selected?.id === "expenses" && <ExpensesPage identity={identity} clinicId={clinicId} />}
    {selected?.id === "quarters" && <QuarterReview identity={identity} periodId={path.split("/")[3]} open={open} />}
    {!selected && <p role="alert">当前账号无权访问该经营页面。</p>}
  </div>;
}
