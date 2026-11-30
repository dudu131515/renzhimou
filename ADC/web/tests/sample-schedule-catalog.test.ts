import { expect, test } from "vitest";
import { createSampleWorkspace } from "../demo/sampleWorkspace";
import type { Candidate } from "../src/features/schedule/appointmentTypes";

type Workspace = ReturnType<typeof createSampleWorkspace>;

async function publishCentralShift(workspace: Workspace, day: string) {
  const scheduler = workspace.transport("scheduler");
  const dentist = workspace.transport("dentist2");
  const { shift_id } = await scheduler<{ shift_id: string }>("/shifts", { method: "POST", body: {
    clinic_id: "central", dentist_id: "2", start_at: day + "T08:30:00+08:00", end_at: day + "T12:00:00+08:00",
  } });
  const route = "/shifts/" + shift_id;
  await scheduler(route + "/submit", { method: "POST" });
  await dentist(route + "/respond", { method: "POST", body: { decision: "ACCEPTED" } });
  await scheduler(route + "/publish", { method: "POST" });
  return shift_id;
}

test("chair unavailability rejects overlapping periods and allows adjacent periods", async () => {
  const manager = createSampleWorkspace().transport("manager");
  function stop(start: string, end: string) {
    return manager("/chairs/1/unavailability", { method: "POST", body: {
      start_at: "2026-11-26T" + start + ":00+08:00", end_at: "2026-11-26T" + end + ":00+08:00", reason: "消毒维护",
    } });
  }
  await stop("09:00", "10:00");
  await expect(stop("09:30", "10:30")).rejects.toMatchObject({ status: 409, error: { code: "RESOURCE_CONFLICT" } });
  await stop("10:00", "10:30");
  const { items } = await manager<{ items: { chair_id: string; unavailability: unknown[] }[] }>("/clinics/central/chairs");
  expect(items.find(chair => chair.chair_id === "1")?.unavailability).toHaveLength(2);
});

test("chair impact uses the type booked on the appointment's claim", async () => {
  const workspace = createSampleWorkspace();
  const scheduler = workspace.transport("scheduler");
  const manager = workspace.transport("manager");
  const { chair_id } = await scheduler<{ chair_id: string }>("/admin/chairs", { method: "POST", body: {
    clinic_id: "central", chair_no: "A-ORTHO", chair_kind: "ORTHODONTIC", status: "AVAILABLE",
  } });
  await scheduler("/catalog/treatments/1", { method: "PATCH", body: {
    treatment_code: "EXAM", treatment_name: "口腔检查", standard_unit: "次", required_chair_kind: "ORTHODONTIC",
  } });
  function stop(chair: string) {
    return manager("/chairs/" + chair + "/unavailability", { method: "POST", body: {
      start_at: "2026-11-26T10:30:00+08:00", end_at: "2026-11-26T11:00:00+08:00", reason: "设备复检",
    } });
  }
  await expect(stop(chair_id)).resolves.toMatchObject({ appointments_to_review: [] });
  await expect(stop("1")).resolves.toMatchObject({ appointments_to_review: [{ appointment_id: "ADC-DEMO-011" }] });
});

test("chair impact excludes an appointment already assigned to a different chair", async () => {
  const manager = createSampleWorkspace().transport("manager");
  function stop(chair: string) {
    return manager("/chairs/" + chair + "/unavailability", { method: "POST", body: {
      start_at: "2026-11-25T15:00:00+08:00", end_at: "2026-11-25T15:30:00+08:00", reason: "设备复检",
    } });
  }
  await expect(stop("2")).resolves.toMatchObject({ appointments_to_review: [] });
  await expect(stop("1")).resolves.toMatchObject({ appointments_to_review: [{ appointment_id: "ADC-DEMO-009" }] });
});

test("withdrawing a shift with an appointment pauses only that shift's new bookings", async () => {
  const workspace = createSampleWorkspace();
  const scheduler = workspace.transport("scheduler");
  const front = workspace.transport("front");
  const date = "2026-11-26";
  const replacementShift = await publishCentralShift(workspace, date);
  const query = "/booking/options?clinic_id=central&treatment_type_id=1&date=" + date;
  const options = async () => (await front<{ items: Candidate[] }>(query)).items;
  expect((await options()).some(slot => slot.shift_id === "5")).toBe(true);
  const route = "/shifts/5";
  await expect(scheduler(route + "/withdraw", { method: "POST", body: { reason: "临时停诊" } })).rejects.toMatchObject({
    status: 409, error: { details: { appointments: [expect.objectContaining({ appointment_id: "ADC-DEMO-011" })] } },
  });
  const remaining = await options();
  expect(remaining.some(slot => slot.shift_id === "5")).toBe(false);
  expect(remaining.some(slot => slot.shift_id === replacementShift)).toBe(true);
});

test("the affected booking lists alternatives from another shift at the same clinic", async () => {
  const workspace = createSampleWorkspace();
  const scheduler = workspace.transport("scheduler");
  const replacementShift = await publishCentralShift(workspace, "2026-11-26");
  const route = "/shifts/5";
  const { items } = await scheduler<{ items: { appointment_id: string; same_clinic_options: Candidate[] }[] }>(route + "/affected-appointments");
  expect(items).toHaveLength(1);
  expect(items[0]).toMatchObject({ appointment_id: "ADC-DEMO-011", same_clinic_options: expect.any(Array) });
  expect(items[0].same_clinic_options.length).toBeGreaterThan(0);
  expect(items[0].same_clinic_options.every(slot => slot.shift_id === replacementShift && slot.clinic_id === "central")).toBe(true);
});

test("successful withdrawal releases outstanding holds on the cancelled shift", async () => {
  const workspace = createSampleWorkspace();
  const scheduler = workspace.transport("scheduler");
  const front = workspace.transport("front");
  const date = "2026-11-30";
  const shift = await publishCentralShift(workspace, date);
  const { items: [slot] } = await front<{ items: Candidate[] }>("/booking/options?clinic_id=central&treatment_type_id=1&date=" + date);
  expect(slot.shift_id).toBe(shift);
  const hold = await front<{ claim_id: string; payment: { deposit_id: string } }>("/holds", { method: "POST", body: {
    ...slot, patient_id: "1",
  } });
  await expect(scheduler("/shifts/" + shift + "/withdraw", { method: "POST", body: { reason: "门店临时停诊" } }))
    .resolves.toMatchObject({ status: "CANCELLED" });
  await expect(front("/holds/" + hold.claim_id)).resolves.toMatchObject({ status: "RELEASED" });
  await expect(front("/deposit-payments/" + hold.payment.deposit_id + "/simulate", { method: "POST" })).rejects.toMatchObject({ status: 409 });
});

test("a future price version stays in history until its effective date", async () => {
  const headquarters = createSampleWorkspace().transport("scheduler");
  const route = "/catalog/treatments/1/prices";
  const history = await headquarters<{ items: { price_id: string; effective_to: string | null }[] }>(route);
  const current = history.items.find(row => row.effective_to === null)!;
  await headquarters(route, { method: "POST", body: {
    unit_price: "95.00", effective_from: "2026-12-01", effective_to: null,
    replace_price_id: current.price_id, replace_effective_to: "2026-12-01",
  } });
  const refreshed = await headquarters<{ items: { treatment_type_id: string; current_unit_price: string }[] }>("/catalog/treatments");
  expect(refreshed.items.find(row => row.treatment_type_id === "1")?.current_unit_price).toBe("80.00");
  await expect(headquarters(route)).resolves.toMatchObject({ items: [
    expect.objectContaining({ unit_price: "95.00", effective_from: "2026-12-01" }),
    expect.objectContaining({ price_id: current.price_id, effective_to: "2026-12-01" }),
    expect.anything(),
  ] });
});

test("treatment items snapshot the effective price for the visit business date", async () => {
  const workspace = createSampleWorkspace();
  const scheduler = workspace.transport("scheduler");
  const front = workspace.transport("front");
  const dentist = workspace.transport("dentist");
  const todayDentist = workspace.transport("dentist2");
  const prices = "/catalog/treatments/1/prices";
  const { items } = await scheduler<{ items: { price_id: string; effective_to: string | null }[] }>(prices);
  await scheduler(prices, { method: "POST", body: {
    unit_price: "95.00", effective_from: "2026-11-26", effective_to: null,
    replace_price_id: items.find(row => row.effective_to === null)?.price_id, replace_effective_to: "2026-11-26",
  } });
  const today = await todayDentist<{ visit_id: string }>("/visits/ADC-DEMO-009");
  const item = { method: "POST", body: { treatment_type_id: "1", units: "1" } } as const;
  await expect(todayDentist("/visits/" + today.visit_id + "/treatment-items", item))
    .resolves.toMatchObject({ unit_price: "80.00", amount: "80.00" });

  const appointment = "/appointments/ADC-DEMO-011";
  const claim = { expected_claim_id: "ADC-DEMO-011" };
  await front(appointment + "/check-in", { method: "POST", body: { ...claim, identity_confirmed: true } });
  const { items: [chair] } = await front<{ items: { chair_id: string }[] }>(appointment + "/chair-options");
  await front(appointment + "/assign-chair", { method: "POST", body: { ...claim, chair_id: chair.chair_id } });
  await dentist(appointment + "/allergy-reviews", { method: "POST", body: {
    ...claim, expected_version: "0", status: "KNOWN", allergies: [{ allergen: "乳胶" }],
  } });
  const future = await dentist<{ visit_id: string }>(appointment + "/start-visit", { method: "POST", body: claim });
  await expect(dentist("/visits/" + future.visit_id + "/treatment-items", item))
    .resolves.toMatchObject({ unit_price: "95.00", amount: "95.00" });
});
