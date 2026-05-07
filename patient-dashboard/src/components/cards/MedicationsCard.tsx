import type { CSSProperties } from "react";
import { codeLabel, listMedicationRequests } from "../../api/fhirReads";
import type { MedicationRequest } from "../../types/fhir";
import { Card } from "./Card";

interface Props {
  patientId: string | null;
}

/** R7 Medications — active MedicationRequests. We pull all and filter to
 *  status=active client-side; OpenEMR's status param filtering is inconsistent
 *  across builds and a 30-row patient is small enough to filter locally. */
export function MedicationsCard({ patientId }: Props): JSX.Element {
  return (
    <Card<MedicationRequest[]>
      title="Medications"
      patientId={patientId}
      loader={listMedicationRequests}
      empty={(d) => activeOnly(d).length === 0}
      resourceLabel="active medications"
      render={(all) => {
        const items = activeOnly(all);
        return (
          <ul style={list}>
            {items.map((m) => (
              <li key={m.id} style={row}>
                <span style={primary}>{codeLabel(m.medicationCodeableConcept)}</span>
                {m.dosageInstruction?.[0]?.text && (
                  <span style={secondary}>{m.dosageInstruction[0].text}</span>
                )}
              </li>
            ))}
          </ul>
        );
      }}
    />
  );
}

function activeOnly(rs: MedicationRequest[]): MedicationRequest[] {
  return rs.filter((m) => (m.status || "").toLowerCase() === "active");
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
  flexDirection: "column",
  gap: 1,
};

const primary: CSSProperties = { fontWeight: 500 };
const secondary: CSSProperties = { color: "#555", fontSize: "0.85em" };
