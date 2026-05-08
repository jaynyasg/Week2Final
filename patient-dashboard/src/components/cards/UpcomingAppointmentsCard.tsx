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
  const d = new Date(iso);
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
  color: "#555",
  fontSize: "0.85em",
  overflow: "hidden",
  textOverflow: "ellipsis",
  whiteSpace: "nowrap",
};

const badge: CSSProperties = {
  fontSize: "0.75em",
  padding: "1px 6px",
  borderRadius: 4,
  background: "#eef1f5",
  color: "#555",
  alignSelf: "flex-start",
};

const joinBtn: CSSProperties = {
  fontSize: "0.85em",
  padding: "4px 10px",
  borderRadius: 4,
  background: "#1a73e8",
  color: "#fff",
  textDecoration: "none",
  whiteSpace: "nowrap",
  flexShrink: 0,
};
