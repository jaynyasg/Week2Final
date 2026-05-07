import type { CSSProperties } from "react";
import { codeLabel, listAllergies } from "../../api/fhirReads";
import type { AllergyIntolerance } from "../../types/fhir";
import { Card } from "./Card";

interface Props {
  patientId: string | null;
}

export function AllergiesCard({ patientId }: Props): JSX.Element {
  return (
    <Card<AllergyIntolerance[]>
      title="Allergies"
      patientId={patientId}
      loader={listAllergies}
      empty={(d) => d.length === 0}
      resourceLabel="allergies"
      render={(items) => (
        <ul style={list}>
          {items.map((a) => {
            const reactionDisplay = (a.reaction ?? [])
              .flatMap((r) => r.manifestation ?? [])
              .map(codeLabel)
              .filter((s) => s !== "—")
              .join(", ");
            return (
              <li key={a.id} style={row}>
                <span style={primary}>{codeLabel(a.code)}</span>
                {reactionDisplay && (
                  <span style={secondary}>→ {reactionDisplay}</span>
                )}
                {a.clinicalStatus?.coding?.[0]?.code && (
                  <span style={badge}>{a.clinicalStatus.coding[0].code}</span>
                )}
              </li>
            );
          })}
        </ul>
      )}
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
const secondary: CSSProperties = { color: "#555", fontSize: "0.9em" };

const badge: CSSProperties = {
  fontSize: "0.75em",
  padding: "1px 6px",
  borderRadius: 4,
  background: "#eef1f5",
  color: "#555",
  textTransform: "lowercase",
};
