import type { CSSProperties, ReactNode } from "react";
import { useCallback, useEffect, useState } from "react";
import { fetchMe, logout, redirectToLogin, type Me } from "./api/dashboardApi";
import { readPatient } from "./api/fhirReads";
import type { Patient } from "./types/fhir";
import { PatientHeader } from "./components/PatientHeader";
import { PatientPicker } from "./components/PatientPicker";
import { AllergiesCard } from "./components/cards/AllergiesCard";
import { ConditionsCard } from "./components/cards/ConditionsCard";
import { MedicationsCard } from "./components/cards/MedicationsCard";
import { PrescriptionsCard } from "./components/cards/PrescriptionsCard";
import { CareTeamCard } from "./components/cards/CareTeamCard";
import { UpcomingAppointmentsCard } from "./components/cards/UpcomingAppointmentsCard";

type AuthState =
  | { status: "loading" }
  | { status: "unauthenticated" }
  | { status: "authenticated"; me: Me }
  | { status: "error"; error: string };

export function App(): JSX.Element {
  const [auth, setAuth] = useState<AuthState>({ status: "loading" });
  const [patientId, setPatientId] = useState<string | null>(null);
  const [patient, setPatient] = useState<Patient | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchMe()
      .then((me) => {
        if (cancelled) return;
        setAuth(me ? { status: "authenticated", me } : { status: "unauthenticated" });
      })
      .catch((e: Error) => {
        if (!cancelled) setAuth({ status: "error", error: e.message });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!patientId) {
      setPatient(null);
      return;
    }
    let cancelled = false;
    readPatient(patientId)
      .then((p) => {
        if (!cancelled) setPatient(p);
      })
      .catch(() => {
        if (!cancelled) setPatient(null);
      });
    return () => {
      cancelled = true;
    };
  }, [patientId]);

  const onPatientChange = useCallback((id: string) => setPatientId(id), []);

  if (auth.status === "loading") return <Shell><p>Loading session...</p></Shell>;
  if (auth.status === "error") {
    return (
      <Shell>
        <p style={{ color: "crimson" }}>Failed to load session: {auth.error}</p>
        <button onClick={redirectToLogin}>Try logging in</button>
      </Shell>
    );
  }
  if (auth.status === "unauthenticated") {
    return (
      <Shell>
        <p>Not signed in.</p>
        <button onClick={redirectToLogin}>Sign in via OpenEMR</button>
      </Shell>
    );
  }

  const { me } = auth;
  return (
    <Shell>
      <header style={topBar}>
        <div>
          <strong>Clinical Co-Pilot - Patient Dashboard</strong>
          <div style={subText}>
            Signed in as {me.name || me.sub || "(unknown)"}
            {me.fhirUser ? ` - ${shortFhirUser(me.fhirUser)}` : ""}
          </div>
        </div>
        <button onClick={() => logout()}>Sign out</button>
      </header>

      <PatientPicker selectedId={patientId} onChange={onPatientChange} />

      {patient ? (
        <PatientHeader patient={patient} />
      ) : patientId ? (
        <div style={emptyHeader}>Loading patient...</div>
      ) : null}

      <section style={cardsGrid}>
        <AllergiesCard patientId={patientId} />
        <ConditionsCard patientId={patientId} />
        <MedicationsCard patientId={patientId} />
        <PrescriptionsCard patientId={patientId} />
        <CareTeamCard patientId={patientId} />
        <UpcomingAppointmentsCard patientId={patientId} />
      </section>

      <section style={comingSoon}>
        <h3 style={{ margin: "0 0 8px", fontSize: "1em" }}>Upcoming work</h3>
        <ul style={{ margin: 0, paddingLeft: 18, color: "#555", fontSize: "0.9em" }}>
          <li>Hourly on-call scheduling - guided handoff to legacy OpenEMR (F1, U5)</li>
          <li>Hybrid nav: deep-link into legacy OpenEMR chart screens (R12, U6)</li>
        </ul>
      </section>
    </Shell>
  );
}

function shortFhirUser(uri: string): string {
  const m = uri.match(/(Person|Practitioner)\/([^/?#]+)/);
  return m ? `${m[1]}/${m[2].slice(0, 8)}...` : uri;
}

function Shell({ children }: { children: ReactNode }) {
  return (
    <div style={shell}>
      <div style={inner}>{children}</div>
    </div>
  );
}

const shell: CSSProperties = {
  fontFamily: "system-ui, -apple-system, Segoe UI, Roboto, sans-serif",
  background: "#f3f5f8",
  minHeight: "100vh",
};

const inner: CSSProperties = {
  maxWidth: 1100,
  margin: "0 auto",
  padding: "16px",
  display: "flex",
  flexDirection: "column",
  gap: 12,
};

const topBar: CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  paddingBottom: 8,
  borderBottom: "1px solid #d9dee5",
};

const subText: CSSProperties = { fontSize: "0.85em", color: "#666" };

const emptyHeader: CSSProperties = {
  padding: "12px 16px",
  background: "#f7f9fc",
  border: "1px solid #d9dee5",
  borderRadius: 8,
  color: "#888",
};

const cardsGrid: CSSProperties = {
  display: "grid",
  gap: 12,
  gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
};

const comingSoon: CSSProperties = {
  padding: 12,
  border: "1px dashed #c5cdd6",
  borderRadius: 8,
  background: "#fafbfc",
};
