import type { CSSProperties } from "react";
import { codeLabel, listConditions } from "../../api/fhirReads";
import type { Condition } from "../../types/fhir";
import { Card } from "./Card";

interface Props {
  patientId: string | null;
}

/** R7 Problem List — FHIR Condition resources for the patient. */
export function ConditionsCard({ patientId }: Props): JSX.Element {
  return (
    <Card<Condition[]>
      title="Problem List"
      patientId={patientId}
      loader={listConditions}
      empty={(d) => d.length === 0}
      resourceLabel="conditions"
      render={(items) => {
        const sorted = items.slice().sort((a, b) => {
          const da = a.onsetDateTime || a.recordedDate || "";
          const db = b.onsetDateTime || b.recordedDate || "";
          return db.localeCompare(da);
        });
        return (
          <ul style={list}>
            {sorted.map((c) => (
              <li key={c.id} style={row}>
                <span style={primary}>{codeLabel(c.code)}</span>
                {(c.onsetDateTime || c.recordedDate) && (
                  <span style={secondary}>
                    {(c.onsetDateTime || c.recordedDate || "").slice(0, 10)}
                  </span>
                )}
                {c.clinicalStatus?.coding?.[0]?.code && (
                  <span style={badge}>{c.clinicalStatus.coding[0].code}</span>
                )}
              </li>
            ))}
          </ul>
        );
      }}
    />
  );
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
const secondary: CSSProperties = { color: "#666", fontSize: "0.85em" };
const badge: CSSProperties = {
  fontSize: "0.75em",
  padding: "1px 6px",
  borderRadius: 4,
  background: "#eef1f5",
  color: "#555",
};
