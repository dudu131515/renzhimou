import { expect, test } from "vitest";
import { createSampleWorkspace, sampleDate } from "../demo/sampleWorkspace";

const expense = {
  clinic_id: "central", period_id: "4", expense_category: "设备维护", amount: "90.25", evidence_ref: "EX-090",
};

test("a manager can run reconciliation for a newly authorized clinic", async () => {
  const workspace = createSampleWorkspace();
  const admin = workspace.transport("scheduler");
  const manager = workspace.transport("manager");
  const clinic = await admin<{ clinic_id: string }>("/admin/clinics", { method: "POST", body: {
    clinic_no: "ADC-WEST", name: "西区门诊", address: "西街 8 号", status: "ACTIVE",
  } });
  await admin("/admin/access/employees/5/grants", { method: "POST", body: {
    clinic_id: clinic.clinic_id, role_code: "CLINIC_MANAGER", granted: true, expected_granted: false, reason: "临时调配",
  } });
  await expect(manager("/billing/reconciliation?clinic_id=" + clinic.clinic_id + "&date=" + sampleDate)).resolves.toMatchObject({
    clinic_name: "西区门诊", settled: [], pending: [], refund_due: [], retained: [],
    totals: { deposit_net: "0.00", treatment_net: "0.00" },
  });
});

test("expense lists only show clinics the actor can read", async () => {
  const workspace = createSampleWorkspace();
  const manager = workspace.transport("manager");
  await expect(manager("/expenses?clinic_id=river")).rejects.toMatchObject({ status: 403 });
  await expect(workspace.transport("dentist")("/expenses")).rejects.toMatchObject({ status: 403 });
  const { items } = await manager<{ items: { clinic_id: string }[] }>("/expenses");
  expect(items.length).toBeGreaterThan(0);
  expect(new Set(items.map(item => item.clinic_id))).toEqual(new Set(["central"]));
});

test.each([
  ["DIRECT", "3"], ["DIRECT", null], ["SHARED", "1"], ["UNKNOWN", null],
])("expense recording rejects scope %s paired with dentist %s", async (scope, dentist_id) => {
  const manager = createSampleWorkspace().transport("manager");
  await expect(manager("/expenses", { method: "POST", body: { ...expense, scope, dentist_id } })).rejects.toMatchObject({ status: 400 });
});

test("a valid direct expense retains its local dentist and evidence", async () => {
  const manager = createSampleWorkspace().transport("manager");
  const body = { ...expense, scope: "DIRECT", dentist_id: "1" };
  const saved = await manager<{ expense_id: string }>("/expenses", { method: "POST", body });
  await expect(manager("/expenses?clinic_id=central&period_id=4")).resolves.toMatchObject({
    items: [expect.objectContaining({ ...body, expense_id: saved.expense_id }), ...Array(3).fill(expect.any(Object))],
  });
});

test("a manager's correction alert reflects outstanding approvals", async () => {
  const manager = createSampleWorkspace().transport("manager");
  const alerts = "/workbench/alerts?clinic_id=central&date=" + sampleDate;
  await expect(manager(alerts)).resolves.toMatchObject({ corrections: true });
  await manager("/corrections/COR-DEMO-046/decision", { method: "POST", body: { decision: "REJECTED", reason: "凭据不足" } });
  await expect(manager(alerts)).resolves.toMatchObject({ corrections: false });
});

test("an upcoming confirmed appointment alone does not require front desk attention", async () => {
  const front = createSampleWorkspace().transport("front");
  await expect(front("/workbench/alerts?clinic_id=central&date=2026-11-26")).resolves.toMatchObject({ schedule: false });
});

test("canceling an appointment carries its refund into that clinic's daily reconciliation", async () => {
  const front = createSampleWorkspace().transport("front");
  const route = "/appointments/ADC-DEMO-011";
  const quote = await front<{expected_claim_id: string; refund_amount: string}>(route + "/cancellation-quote");
  const saved = await front<{refund: {refund_id: string; amount: string}}>(route + "/cancel", {method: "POST", body: {
    cause: "PATIENT", expected_claim_id: quote.expected_claim_id, quoted_refund_amount: quote.refund_amount,
    reason: "行程调整",
  }});
  expect(Number(saved.refund.amount)).toBeGreaterThan(0);
  await expect(front("/billing/reconciliation?clinic_id=central&date=" + sampleDate)).resolves.toMatchObject({
    settled: expect.arrayContaining([expect.objectContaining({id: saved.refund.refund_id, kind: "DEPOSIT_REFUND",
      amount: quote.refund_amount, source: {kind: "appointment", id: "ADC-DEMO-011"}})]),
  });
});
