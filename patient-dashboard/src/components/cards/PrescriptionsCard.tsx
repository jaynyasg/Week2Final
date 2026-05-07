import type { CSSProperties } from "react";
import { codeLabel, listMedicationRequests } from "../../api/fhirReads";
import type { MedicationRequest } from "../../types/fhir";
import { Card } from "./Card";

interface Props {
  patientId: string | null;
}

/** R7 Prescriptions — historical/past MedicationRequests. We surface non-active
 *  records (completed, stopped, cancelled, on-hold, draft, intent=plan/order
 *  with status≠active) so this card complements the Medications card. Both pull
 *  from MedicationRequest because OpenEMR exposes one resource for both — that
 *  framing is documented in migration.md. */
export function PrescriptionsCard({ patientId }: Props): JSX.Element {
  return (
    <Card<MedicationRequest[]>
      title="Prescriptions (history)"
      patientId={patientId}
      loader={listMedicationRequests}
      empty={(d) => historical(d).length === 0}
      resourceLabel="prescription history"
      render={(all) => {
        const items = historical(all)
          .slice()
          .sort((a, b) => (b.authoredOn || "").localeCompare(a.authoredOn || ""))
          .slice(0, 8);
        return (
          <ul style={list}>
            {items.map((m) => (
              <li key={m.id} style={row}>
                <span style={primary}>{codeLabel(m.medicationCodeableConcept)}</span>
                <span style={secondary}>
                  {(m.authoredOn || "").slice(0, 10) || "—"}
                  {m.status ? ` · ${m.status}` : ""}
                </span>
              </li>
            ))}
          </ul>
        );
      }}
    />
  );
}

function historical(rs: MedicationRequest[]): MedicationRequest[] {
  return rs.filter((m) => (m.status || "").toLowerCase() !== "active");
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
const secondary: CSSProperties = { color: "#666", fontSize: "0.85em" };
