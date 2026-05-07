import type { CSSProperties, ReactNode } from "react";
import { patientAge, patientDisplayName, patientMrn } from "../api/fhirReads";
import type { Patient } from "../types/fhir";

interface Props {
  patient: Patient;
}

/** R6: Persistent patient header — name, DOB, sex, MRN, active status. */
export function PatientHeader({ patient }: Props): JSX.Element {
  const name = patientDisplayName(patient);
  const mrn = patientMrn(patient);
  const age = patientAge(patient.birthDate);
  const dob = patient.birthDate || "—";
  const gender = patient.gender || "—";
  const active = patient.active !== false;

  return (
    <section style={shell}>
      <div style={leftCol}>
        <div style={nameRow}>{name}</div>
        <div style={subRow}>
          <Field label="DOB" value={`${dob}${age !== null ? ` (age ${age})` : ""}`} />
          <Field label="Sex" value={gender} />
          <Field label="MRN" value={mrn} />
          <Field
            label="Status"
            value={
              <span style={active ? activePill : inactivePill}>
                {active ? "active" : "inactive"}
              </span>
            }
          />
        </div>
      </div>
    </section>
  );
}

function Field({ label, value }: { label: string; value: ReactNode }) {
  return (
    <span style={field}>
      <span style={fieldLabel}>{label}</span>
      <span style={fieldValue}>{value}</span>
    </span>
  );
}

const shell: CSSProperties = {
  background: "#f7f9fc",
  border: "1px solid #d9dee5",
  borderRadius: 8,
  padding: "12px 16px",
  display: "flex",
  alignItems: "center",
  gap: 16,
};

const leftCol: CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 4,
  minWidth: 0,
  flex: 1,
};

const nameRow: CSSProperties = {
  fontSize: "1.15em",
  fontWeight: 600,
  color: "#222",
};

const subRow: CSSProperties = {
  display: "flex",
  flexWrap: "wrap",
  gap: 16,
  fontSize: "0.9em",
  color: "#444",
};

const field: CSSProperties = { display: "inline-flex", gap: 6 };
const fieldLabel: CSSProperties = { color: "#777", fontWeight: 500 };
const fieldValue: CSSProperties = { color: "#222" };

const pillBase: CSSProperties = {
  padding: "1px 8px",
  borderRadius: 999,
  fontSize: "0.85em",
};

const activePill: CSSProperties = {
  ...pillBase,
  background: "#e1f7e7",
  color: "#1b6e3a",
};

const inactivePill: CSSProperties = {
  ...pillBase,
  background: "#f5e0e0",
  color: "#8a2424",
};
