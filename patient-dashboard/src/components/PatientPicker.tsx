import type { CSSProperties } from "react";
import { useEffect, useMemo, useState } from "react";
import { listPatients, patientDisplayName, patientMrn } from "../api/fhirReads";
import type { Patient } from "../types/fhir";

interface Props {
  selectedId: string | null;
  onChange: (id: string) => void;
}

const LS_KEY = "patient-dashboard.selectedPatientId";

/** Loads the user's accessible patients on mount, renders a dropdown, and
 *  persists the selection to localStorage. Default selection: localStorage
 *  value if still present in the panel, else first patient in the list. */
export function PatientPicker({ selectedId, onChange }: Props): JSX.Element {
  const [patients, setPatients] = useState<Patient[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listPatients()
      .then((list) => {
        if (cancelled) return;
        const sorted = list.slice().sort((a, b) =>
          patientDisplayName(a).localeCompare(patientDisplayName(b)),
        );
        setPatients(sorted);
        if (!selectedId && sorted.length > 0) {
          const stored = localStorage.getItem(LS_KEY);
          const initial =
            (stored && sorted.find((p) => p.id === stored)?.id) || sorted[0].id;
          onChange(initial);
        }
      })
      .catch((e: Error) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, onChange]);

  const options = useMemo(
    () =>
      (patients ?? []).map((p) => ({
        id: p.id,
        label: `${patientDisplayName(p)} · ${patientMrn(p).slice(0, 8)}…`,
      })),
    [patients],
  );

  if (error) {
    return (
      <div style={shell}>
        <span style={{ color: "crimson" }}>Couldn't load patients: {error}</span>
      </div>
    );
  }
  if (patients === null) {
    return <div style={shell}>Loading patients…</div>;
  }
  if (patients.length === 0) {
    return (
      <div style={shell}>
        <span>No patients in your panel.</span>
      </div>
    );
  }

  return (
    <div style={shell}>
      <label htmlFor="patient-picker" style={{ color: "#555" }}>
        Patient ({patients.length} in panel):
      </label>
      <select
        id="patient-picker"
        value={selectedId ?? ""}
        onChange={(e) => {
          const id = e.target.value;
          localStorage.setItem(LS_KEY, id);
          onChange(id);
        }}
        style={select}
      >
        {options.map((o) => (
          <option key={o.id} value={o.id}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

const shell: CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: 8,
  padding: "8px 12px",
  border: "1px solid #d9dee5",
  borderRadius: 8,
  background: "#fff",
};

const select: CSSProperties = {
  flex: 1,
  padding: "6px 8px",
  borderRadius: 4,
  border: "1px solid #ccc",
  background: "#fff",
  fontSize: "0.95em",
};
