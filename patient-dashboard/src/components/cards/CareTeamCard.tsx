import type { CSSProperties } from "react";
import { codeLabel, listCareTeams } from "../../api/fhirReads";
import type { CareTeam } from "../../types/fhir";
import { Card } from "./Card";

interface Props {
  patientId: string | null;
}

/** R7 Care Team — practitioners and other participants assigned to the patient. */
export function CareTeamCard({ patientId }: Props): JSX.Element {
  return (
    <Card<CareTeam[]>
      title="Care Team"
      patientId={patientId}
      loader={listCareTeams}
      empty={(d) => totalParticipants(d) === 0}
      resourceLabel="care team members"
      render={(teams) => {
        const rows = teams.flatMap((ct) =>
          (ct.participant ?? []).map((p, idx) => ({
            key: `${ct.id}-${idx}`,
            who: p.member?.display || p.member?.reference || "—",
            role: (p.role ?? []).map(codeLabel).filter((s) => s !== "—").join(", "),
            teamName: ct.name,
            status: ct.status,
          })),
        );
        return (
          <ul style={list}>
            {rows.map((r) => (
              <li key={r.key} style={row}>
                <span style={primary}>{r.who}</span>
                {r.role && <span style={secondary}>{r.role}</span>}
                {r.teamName && <span style={badge}>{r.teamName}</span>}
              </li>
            ))}
          </ul>
        );
      }}
    />
  );
}

function totalParticipants(teams: CareTeam[]): number {
  return teams.reduce((acc, t) => acc + (t.participant?.length ?? 0), 0);
}

const list: CSSProperties = {
  listStyle: "none",
  margin: 0,
  padding: 0,
  display: "flex",
  flexDirection: "column",
  gap: 4,
};

const row: CSSProperties = {
  display: "flex",
  flexWrap: "wrap",
  alignItems: "center",
  gap: 6,
};

const primary: CSSProperties = { fontWeight: 500 };
const secondary: CSSProperties = { color: "#555", fontSize: "0.9em" };
const badge: CSSProperties = {
  fontSize: "0.75em",
  padding: "1px 6px",
  borderRadius: 4,
  background: "#eef1f5",
  color: "#555",
};
