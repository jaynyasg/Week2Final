import type { CSSProperties } from "react";
import { useMemo, useState } from "react";

interface Props {
  /** Currently-selected patient name; shown in handoff instructions. */
  patientName?: string;
  patientId?: string | null;
}

/** R1 / R2 / R3 / R4 / F1 — Ambitious challenge: schedule an on-call video
 *  visit with a standing Google Meet URL.
 *
 *  ADR-006 2026-05-06 amendment: this OpenEMR build blocks all FHIR + Standard
 *  API writes (system/*.write rejected at token endpoint, FHIR POST 404,
 *  password grant disabled). So the SPA can't create the appointment via the
 *  public FHIR API.
 *
 *  Implemented as **one-click server-side proxy** per migration.md plan §U5:
 *  the SPA opens /interface/copilot_appointment_proxy.php (baked into the
 *  OpenEMR Docker image via deploy/Dockerfile.fly + deploy/copilot_appointment_proxy.php).
 *  That PHP endpoint:
 *    1. Validates the legacy PHP session (auth gate).
 *    2. Allow-lists the Referer to the SPA origin (CSRF mitigation).
 *    3. Translates FHIR Patient.id UUID → openemr.patient_data.pid.
 *    4. INSERTs into openemr_postcalendar_events using the same schema as
 *       OpenEMR's add_edit_event.php form save.
 *    5. Redirects to OpenEMR's main screen so the clinician sees the
 *       newly-created appointment.
 *
 *  The clinician clicks once. No form to fill, no Save button, no manual
 *  patient picker. R4 still satisfied: appointment lives authoritatively in
 *  OpenEMR's database (no shadow store), discoverable via the same FHIR
 *  Appointment search the dashboard's UpcomingAppointmentsCard uses (R8).
 *
 *  Session prereq (R15 honest-limit): the user must be signed into OpenEMR's
 *  legacy session at least once per browser session. The card surfaces a
 *  one-time "Sign into OpenEMR" link.
 */
export function OnCallSchedulingCard({ patientName, patientId }: Props): JSX.Element {
  const today = new Date();
  const tomorrow = new Date(today);
  tomorrow.setDate(today.getDate() + 1);
  const tomorrowIso = tomorrow.toISOString().slice(0, 10);

  const [date, setDate] = useState<string>(tomorrowIso);
  const [hour, setHour] = useState<number>(9);
  const [provider, setProvider] = useState<string>("On-call physician");
  const [copied, setCopied] = useState(false);

  const meetUrl = useMemo(() => {
    const env = (import.meta as { env?: { VITE_STANDING_MEET_URL?: string } }).env;
    return env?.VITE_STANDING_MEET_URL || "https://meet.google.com/abc-defg-hij";
  }, []);

  const slotLabel = useMemo(() => {
    const d = new Date(`${date}T${String(hour).padStart(2, "0")}:00:00`);
    return d.toLocaleString(undefined, {
      weekday: "short",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  }, [date, hour]);

  const handoffInstructions = useMemo(() => {
    const parts = [
      patientName ? `Patient: ${patientName}` : null,
      patientId ? `FHIR id: ${patientId}` : null,
      `Slot: ${slotLabel} (1-hour)`,
      `Provider: ${provider}`,
      `Standing Meet URL: ${meetUrl}`,
      `Description (paste into appointment): On-call video visit. Join: ${meetUrl}`,
    ].filter(Boolean);
    return parts.join("\n");
  }, [patientName, patientId, slotLabel, provider, meetUrl]);

  const onCopy = async (): Promise<void> => {
    try {
      await navigator.clipboard.writeText(handoffInstructions);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // Older browsers without clipboard API — fall through silently.
    }
  };

  // Build the proxy URL. The proxy creates the appointment server-side and
  // redirects to OpenEMR's calendar — one-click booking, no form to fill.
  const proxyUrl = useMemo(() => {
    if (!patientId) return null;
    const startTimeStr = `${String(hour).padStart(2, "0")}:00`;
    const description = `On-call video visit. Join: ${meetUrl}`;
    const params = new URLSearchParams({
      site: OPENEMR_SITE,
      date,
      startime: startTimeStr,
      duration: "3600",
      fhir_patient_id: patientId,
      description,
      title: "On-Call Video Visit",
    });
    return `${OPENEMR_BASE}/interface/copilot_appointment_proxy.php?${params.toString()}`;
  }, [date, hour, meetUrl, patientId]);

  // Fallback URL (no patient selected) — opens the legacy form so the user
  // can pick a patient manually. Form-based handoff is still honored as a
  // graceful degradation if the proxy is unavailable.
  const fallbackUrl = useMemo(() => {
    const startTimeStr = `${String(hour).padStart(2, "0")}:00`;
    const params = new URLSearchParams({
      site: OPENEMR_SITE,
      date,
      startime: startTimeStr,
    });
    return `${OPENEMR_BASE}/interface/main/calendar/add_edit_event.php?${params.toString()}`;
  }, [date, hour]);

  return (
    <section style={shell}>
      <h3 style={titleStyle}>Schedule On-Call Video Visit (F1)</h3>
      <p style={note}>
        Hourly slot, standing Google Meet, on-call provider per R1–R4. Clicking{" "}
        <strong>Create On-Call Appointment</strong> calls a server-side proxy
        baked into OpenEMR (<code>copilot_appointment_proxy.php</code>) that
        creates the appointment in one round-trip — no form to fill, no Save
        button. R4 satisfied: OpenEMR's DB is authoritative, no shadow store.
      </p>
      <p style={prereqNote}>
        <strong>Prereq once per session:</strong>{" "}
        <a
          href={LEGACY_LOGIN_URL}
          target="_blank"
          rel="noopener noreferrer"
          style={inlineLink}
        >
          Sign into OpenEMR ↗
        </a>
        {" "}so the proxy can authenticate via the legacy PHP session
        ($_SESSION['authUser']). Without this, OpenEMR redirects to login.
      </p>

      <div style={form}>
        <label style={field}>
          <span style={fieldLabel}>Date</span>
          <input
            type="date"
            value={date}
            min={today.toISOString().slice(0, 10)}
            onChange={(e) => setDate(e.target.value)}
            style={input}
          />
        </label>
        <label style={field}>
          <span style={fieldLabel}>Hour (1-hour slot, R1)</span>
          <select
            value={hour}
            onChange={(e) => setHour(Number(e.target.value))}
            style={input}
          >
            {Array.from({ length: 11 }, (_, i) => i + 7).map((h) => (
              <option key={h} value={h}>
                {h % 12 === 0 ? 12 : h % 12}:00 {h < 12 ? "AM" : "PM"}
              </option>
            ))}
          </select>
        </label>
        <label style={field}>
          <span style={fieldLabel}>Provider (on-call, R3)</span>
          <input
            type="text"
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            style={input}
          />
        </label>
      </div>

      <div style={meetBox}>
        <div style={meetLabel}>Standing Google Meet URL (R2):</div>
        <a href={meetUrl} target="_blank" rel="noopener noreferrer" style={meetLink}>
          {meetUrl}
        </a>
      </div>

      <details style={details}>
        <summary style={detailsSummary}>Handoff context (copy + paste)</summary>
        <pre style={pre}>{handoffInstructions}</pre>
      </details>

      <div style={btnRow}>
        <button onClick={onCopy} style={copyBtn}>
          {copied ? "Copied ✓" : "Copy handoff context"}
        </button>
        {proxyUrl ? (
          <a
            href={proxyUrl}
            target="_blank"
            rel="noopener noreferrer"
            style={primaryBtn}
          >
            Create On-Call Appointment →
          </a>
        ) : (
          <a
            href={fallbackUrl}
            target="_blank"
            rel="noopener noreferrer"
            style={primaryBtnDisabled}
            title="Pick a patient first to enable one-click create"
          >
            Pick a patient first →
          </a>
        )}
      </div>
    </section>
  );
}

const OPENEMR_BASE = "https://clinical-copilot-4kwb.onrender.com";
const OPENEMR_SITE =
  (import.meta as { env?: { VITE_OPENEMR_SITE?: string } }).env
    ?.VITE_OPENEMR_SITE || "default";
const LEGACY_LOGIN_URL = `${OPENEMR_BASE}/interface/login/login.php?site=${OPENEMR_SITE}`;

const shell: CSSProperties = {
  border: "1px solid #d9dee5",
  borderRadius: 8,
  padding: 12,
  background: "#fff",
  display: "flex",
  flexDirection: "column",
  gap: 10,
};

const titleStyle: CSSProperties = { margin: 0, fontSize: "1em", color: "#333" };
const note: CSSProperties = { margin: 0, fontSize: "0.85em", color: "#666", lineHeight: 1.4 };
const prereqNote: CSSProperties = {
  margin: 0,
  padding: "6px 10px",
  fontSize: "0.85em",
  color: "#5b3a1a",
  background: "#fff8e1",
  border: "1px solid #f5d893",
  borderRadius: 6,
  lineHeight: 1.4,
};
const inlineLink: CSSProperties = {
  color: "#1a73e8",
  textDecoration: "underline",
  fontWeight: 600,
};

const form: CSSProperties = {
  display: "grid",
  gap: 8,
  gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))",
};

const field: CSSProperties = { display: "flex", flexDirection: "column", gap: 2 };
const fieldLabel: CSSProperties = { fontSize: "0.8em", color: "#555" };
const input: CSSProperties = {
  padding: "5px 8px",
  borderRadius: 4,
  border: "1px solid #ccc",
  fontSize: "0.9em",
};

const meetBox: CSSProperties = {
  padding: 8,
  background: "#f7f9fc",
  border: "1px solid #d9dee5",
  borderRadius: 6,
};
const meetLabel: CSSProperties = { fontSize: "0.8em", color: "#555", marginBottom: 2 };
const meetLink: CSSProperties = { color: "#1a73e8", fontSize: "0.9em", wordBreak: "break-all" };

const details: CSSProperties = { fontSize: "0.85em" };
const detailsSummary: CSSProperties = { cursor: "pointer", color: "#555" };
const pre: CSSProperties = {
  margin: "6px 0 0",
  padding: 8,
  background: "#f5f6f8",
  border: "1px solid #e0e3e8",
  borderRadius: 4,
  fontSize: "0.8em",
  whiteSpace: "pre-wrap",
  wordBreak: "break-all",
};

const btnRow: CSSProperties = { display: "flex", gap: 8, flexWrap: "wrap" };
const copyBtn: CSSProperties = {
  padding: "6px 12px",
  background: "#fff",
  border: "1px solid #ccc",
  borderRadius: 4,
  cursor: "pointer",
  fontSize: "0.9em",
};
const primaryBtn: CSSProperties = {
  padding: "6px 12px",
  background: "#1a73e8",
  color: "#fff",
  borderRadius: 4,
  textDecoration: "none",
  fontSize: "0.9em",
  fontWeight: 500,
};
const primaryBtnDisabled: CSSProperties = {
  padding: "6px 12px",
  background: "#9ca3af",
  color: "#fff",
  borderRadius: 4,
  textDecoration: "none",
  fontSize: "0.9em",
  fontWeight: 500,
  cursor: "not-allowed",
};
