import { useEffect, useState } from "react";
import { fetchMe, logout, redirectToLogin, type Me } from "./api/dashboardApi";

type AuthState =
  | { status: "loading" }
  | { status: "unauthenticated" }
  | { status: "authenticated"; me: Me }
  | { status: "error"; error: string };

/**
 * Root shell. On mount calls /dashboard/api/me; if 401 redirects to BFF
 * login (which in turn 302s to OpenEMR's /oauth2/default/authorize). Once
 * authenticated, renders the dashboard layout — patient header, five
 * clinical cards, upcoming appointments, calendar/handoff. Cards are stubs
 * for now; U3/U4/U5 will populate them via fhirGet().
 */
export function App(): JSX.Element {
  const [auth, setAuth] = useState<AuthState>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    fetchMe()
      .then((me) => {
        if (cancelled) return;
        if (me === null) {
          setAuth({ status: "unauthenticated" });
        } else {
          setAuth({ status: "authenticated", me });
        }
      })
      .catch((e: Error) => {
        if (cancelled) return;
        setAuth({ status: "error", error: e.message });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (auth.status === "loading") {
    return <Shell><p>Loading session…</p></Shell>;
  }
  if (auth.status === "error") {
    return (
      <Shell>
        <p style={{ color: "crimson" }}>Failed to load session: {auth.error}</p>
        <button onClick={() => redirectToLogin()}>Try logging in</button>
      </Shell>
    );
  }
  if (auth.status === "unauthenticated") {
    return (
      <Shell>
        <p>Not signed in.</p>
        <button onClick={() => redirectToLogin()}>Sign in via OpenEMR</button>
      </Shell>
    );
  }

  const { me } = auth;
  return (
    <Shell>
      <header style={headerStyle}>
        <div>
          <strong>Clinical Co-Pilot — Patient Dashboard</strong>
          <div style={{ fontSize: "0.85em", color: "#555" }}>
            Signed in as {me.name || me.sub || "(unknown)"}
            {me.fhirUser ? ` · ${me.fhirUser}` : ""}
          </div>
        </div>
        <button onClick={() => logout()}>Sign out</button>
      </header>

      <main style={mainStyle}>
        <PatientHeaderStub />
        <CardsGrid />
        <AppointmentsStub />
        <ScheduleHandoffStub />
        <LegacyNavStub />
      </main>
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ fontFamily: "system-ui, sans-serif", padding: 16 }}>
      {children}
    </div>
  );
}

function PatientHeaderStub() {
  return <Card title="Patient header (R6)">U3 will populate from FHIR Patient.</Card>;
}

function CardsGrid() {
  return (
    <section style={{ display: "grid", gap: 12, gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))" }}>
      <Card title="Allergies (R7)">U3 — patient/AllergyIntolerance.read</Card>
      <Card title="Problem List (R7)">U3 — patient/Condition.read</Card>
      <Card title="Medications (R7)">U3 — patient/MedicationRequest.read</Card>
      <Card title="Prescriptions (R7)">U3 — patient/MedicationRequest.read filtered</Card>
      <Card title="Care Team (R7)">U3 — patient/CareTeam.read</Card>
    </section>
  );
}

function AppointmentsStub() {
  return <Card title="Upcoming Appointments (R8)">U4 will populate from FHIR Appointment + standing Meet link.</Card>;
}

function ScheduleHandoffStub() {
  return <Card title="Schedule on-call visit (Ambitious F1)">U5 — slot picker → guided handoff to legacy OpenEMR calendar.</Card>;
}

function LegacyNavStub() {
  return <Card title="Hybrid: open in legacy OpenEMR (R12)">U6 will list deep links to legacy chart screens.</Card>;
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section style={cardStyle}>
      <h3 style={{ margin: "0 0 8px", fontSize: "1em" }}>{title}</h3>
      <div style={{ fontSize: "0.9em", color: "#444" }}>{children}</div>
    </section>
  );
}

const headerStyle: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  paddingBottom: 12,
  marginBottom: 16,
  borderBottom: "1px solid #ddd",
};

const mainStyle: React.CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 16,
};

const cardStyle: React.CSSProperties = {
  border: "1px solid #ddd",
  borderRadius: 8,
  padding: 12,
  background: "#fff",
};
