import type { CSSProperties } from "react";
import {
  appointmentMeetUrl,
  listFutureAppointments,
} from "../../api/fhirReads";
import type { Appointment } from "../../types/fhir";
import { Card } from "./Card";

interface Props {
  patientId: string | null;
}

/** R8: Sixth dashboard section — future appointments from FHIR Appointment.
 *  R2: Surfaces a standing Google Meet URL when it appears in the
 *  appointment's description / comment / participant.actor.display
 *  (per migration.md, U5 calendar handoff writes the Meet URL into the
 *  description field of legacy OpenEMR's appointment record). */
export function UpcomingAppointmentsCard({ patientId }: Props): JSX.Element {
  return (
    <Card<Appointment[]>
      title="Upcoming Appointments"
      patientId={patientId}
      loader={listFutureAppointments}
      empty={(d) => d.length === 0}
      resourceLabel="upcoming appointments"
      render={(items) => (
        <ul style={list}>
          {items.slice(0, 6).map((a) => {
            const meetUrl = appointmentMeetUrl(a);
            const startLabel = formatStart(a.start);
            return (
              <li key={a.id} style={row}>
                <div style={leftCol}>
                  <span style={primary}>{startLabel}</span>
                  {a.description && (
                    <span style={secondary}>{truncate(a.description, 80)}</span>
                  )}
                  {a.status && <span style={badge}>{a.status}</span>}
                </div>
                {meetUrl && (
                  <a
                    href={meetUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={joinBtn}
                    title={meetUrl}
                  >
                    Join Meet
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      )}
    />
  );
}

function formatStart(iso?: string): string {
  if (!iso) return "—";
  // OpenEMR's FHIR endpoint emits Appointment.start with a bogus "Z" suffix —
  // the underlying pc_startTime column has no timezone awareness, so the time
  // is actually local-naïve. Strip the Z (and any explicit offset) and parse
  // as local so the displayed hour matches what was stored AND matches what
  // OpenEMR's calendar UI shows. See migration.md "Calendar handoff" for the
  // full timezone-handling rationale.
  const local = iso.replace(/Z$/, "").replace(/[+-]\d{2}:?\d{2}$/, "");
  const d = new Date(local);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function truncate(s: string, n: number): string {
  return s.length <= n ? s : s.slice(0, n - 1) + "…";
}

const list: CSSProperties = {
  listStyle: "none",
  margin: 0,
  padding: 0,
  display: "flex",
  flexDirection: "column",
  gap: 6,
};

const row: CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  gap: 8,
};

const leftCol: CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 1,
  minWidth: 0,
  flex: 1,
};

const primary: CSSProperties = { fontWeight: 500 };
const secondary: CSSProperties = {
  fontSize: "0.8em",
  color: "#666",
  whiteSpace: "nowrap",
  overflow: "hidden",
  textOverflow: "ellipsis",
};
const badge: CSSProperties = {
  fontSize: "0.75em",
  color: "#555",
  background: "#eef2f7",
  borderRadius: 4,
  padding: "1px 6px",
  display: "inline-block",
  width: "fit-content",
  marginTop: 2,
};
const joinBtn: CSSProperties = {
  padding: "4px 10px",
  background: "#1a73e8",
  color: "#fff",
  borderRadius: 4,
  textDecoration: "none",
  fontSize: "0.85em",
  fontWeight: 500,
  flexShrink: 0,
};
