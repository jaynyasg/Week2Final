// Typed FHIR read helpers. Each fn calls the BFF proxy (`/dashboard/api/fhir/...`)
// via fhirGet() and unwraps the resulting Bundle into a flat array of resources.

import { fhirGet } from "./dashboardApi";
import type {
  Appointment,
  AllergyIntolerance,
  Bundle,
  CareTeam,
  Condition,
  MedicationRequest,
  Patient,
} from "../types/fhir";

/** Pull resources from a FHIR searchset Bundle, defensively. */
function entries<T>(bundle: Bundle<T> | T[] | null | undefined): T[] {
  if (!bundle) return [];
  if (Array.isArray(bundle)) return bundle;
  if (bundle.resourceType !== "Bundle") return [];
  return (bundle.entry ?? [])
    .map((e) => e.resource)
    .filter((r): r is T => Boolean(r));
}

/** Fetch all patients in the user's panel. OpenEMR's FHIR silently returns
 *  total=0 when _count exceeds its (undocumented, low) cap, so we omit
 *  _count entirely and accept the server's default page size. The 117-patient
 *  Synthea seed fits in one default-paged Bundle on this build. */
export async function listPatients(): Promise<Patient[]> {
  const bundle = await fhirGet<Bundle<Patient>>("Patient");
  return entries(bundle);
}

export async function readPatient(id: string): Promise<Patient | null> {
  const r = await fhirGet<Patient | unknown[]>(`Patient/${id}`);
  if (Array.isArray(r)) return null;
  return r && (r as Patient).resourceType === "Patient" ? (r as Patient) : null;
}

export async function listAllergies(patientId: string): Promise<AllergyIntolerance[]> {
  const bundle = await fhirGet<Bundle<AllergyIntolerance>>(
    `AllergyIntolerance?patient=${encodeURIComponent(patientId)}`,
  );
  return entries(bundle);
}

export async function listConditions(patientId: string): Promise<Condition[]> {
  const bundle = await fhirGet<Bundle<Condition>>(
    `Condition?patient=${encodeURIComponent(patientId)}`,
  );
  return entries(bundle);
}

export async function listMedicationRequests(
  patientId: string,
): Promise<MedicationRequest[]> {
  const bundle = await fhirGet<Bundle<MedicationRequest>>(
    `MedicationRequest?patient=${encodeURIComponent(patientId)}`,
  );
  return entries(bundle);
}

export async function listCareTeams(patientId: string): Promise<CareTeam[]> {
  const bundle = await fhirGet<Bundle<CareTeam>>(
    `CareTeam?patient=${encodeURIComponent(patientId)}`,
  );
  return entries(bundle);
}

// ---------------------------------------------------------------------------
// View-model helpers
// ---------------------------------------------------------------------------

/** "Maurice742 Corey514 Brekke496" → "Maurice Brekke" (drop synthea numeric tails). */
export function patientDisplayName(p: Patient): string {
  const n = (p.name ?? [])[0];
  if (!n) return p.id;
  const stripDigits = (s: string): string => s.replace(/\d+$/, "").trim();
  const given = (n.given ?? []).map(stripDigits).filter(Boolean).join(" ");
  const family = stripDigits(n.family ?? "");
  const prefix = (n.prefix ?? []).join(" ").trim();
  const composed = [prefix, given, family].filter(Boolean).join(" ").trim();
  return composed || p.id;
}

/** Best-effort MRN: prefer identifier with type.coding.code === "MR", else first
 *  identifier value, fallback to Patient.id. OpenEMR's Synthea seed uses
 *  type.code === "PT" (patient external identifier), which we accept here. */
export function patientMrn(p: Patient): string {
  const idents = p.identifier ?? [];
  const mr = idents.find((i) =>
    i.type?.coding?.some((c) => c.code === "MR"),
  );
  if (mr?.value) return mr.value;
  if (idents[0]?.value) return idents[0].value;
  return p.id;
}

/** Compute age in years from FHIR birthDate. Returns null if unparseable. */
export function patientAge(birthDate?: string): number | null {
  if (!birthDate) return null;
  const dob = new Date(birthDate);
  if (Number.isNaN(dob.getTime())) return null;
  const now = new Date();
  let age = now.getFullYear() - dob.getFullYear();
  const m = now.getMonth() - dob.getMonth();
  if (m < 0 || (m === 0 && now.getDate() < dob.getDate())) age -= 1;
  return age;
}

/** Best-effort label: code.text → first coding.display → coding.code → "—". */
export function codeLabel(c: { coding?: Array<{ display?: string; code?: string }>; text?: string } | undefined): string {
  if (!c) return "—";
  if (c.text) return c.text;
  const first = c.coding?.[0];
  return first?.display || first?.code || "—";
}

/** R8: future appointments for the patient. OpenEMR's `?date=ge...` filter
 *  is unreliable across builds, so we fetch all and filter client-side. */
export async function listFutureAppointments(
  patientId: string,
): Promise<Appointment[]> {
  const bundle = await fhirGet<Bundle<Appointment>>(
    `Appointment?patient=${encodeURIComponent(patientId)}`,
  );
  const all = entries(bundle);
  const nowIso = new Date().toISOString();
  return all
    .filter((a) => (a.start ?? "") >= nowIso)
    .sort((a, b) => (a.start ?? "").localeCompare(b.start ?? ""));
}

const _MEET_URL_RE = /https?:\/\/[a-z0-9.-]*meet\.google\.com\/[a-z0-9-]+/i;

/** Extract a standing Google Meet URL from any of the appointment's
 *  free-text fields. Per migration.md: U5 calendar-handoff writes the
 *  meet URL into appointment.description; we also check comment and
 *  participant.actor.display as defensive fallbacks. */
export function appointmentMeetUrl(a: Appointment): string | null {
  const haystacks: Array<string | undefined> = [
    a.description,
    a.comment,
    ...(a.participant ?? []).map((p) => p.actor?.display),
  ];
  for (const h of haystacks) {
    if (!h) continue;
    const m = h.match(_MEET_URL_RE);
    if (m) return m[0];
  }
  return null;
}
