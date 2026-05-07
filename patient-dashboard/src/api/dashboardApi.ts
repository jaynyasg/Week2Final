// Thin client for the BFF mounted at /dashboard/* on the clinical-agent
// service (see agent/http/routes_dashboard.py). All FHIR reads go through
// /dashboard/api/fhir/<path>; the BFF attaches the user's bearer token from
// the httpOnly session cookie. The browser never touches an access token.

export type Me = {
  sub?: string;
  fhirUser?: string;
  name?: string;
  email?: string;
  scope?: string;
  expires_at?: number;
};

const BFF_BASE = "/dashboard";

function loginUrl(): string {
  const here = window.location.pathname + window.location.search;
  const ret = encodeURIComponent(here);
  return `${BFF_BASE}/auth/login?return_to=${ret}`;
}

/** Fetch current session identity. Returns null when not authenticated. */
export async function fetchMe(): Promise<Me | null> {
  const r = await fetch(`${BFF_BASE}/api/me`, {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  });
  if (r.status === 401) return null;
  if (!r.ok) throw new Error(`GET /dashboard/api/me failed: ${r.status}`);
  return (await r.json()) as Me;
}

/** Send the browser to the OpenEMR authorize page via the BFF. */
export function redirectToLogin(): void {
  window.location.href = loginUrl();
}

/** Logout and reload (BFF clears its session cookie). */
export async function logout(): Promise<void> {
  await fetch(`${BFF_BASE}/auth/logout`, {
    method: "POST",
    credentials: "same-origin",
  });
  window.location.reload();
}

/**
 * GET an OpenEMR FHIR resource through the BFF proxy.
 *
 * @param path - FHIR path relative to /apis/{site}/fhir, e.g. "Patient/abc"
 *               or "Appointment?patient=abc&date=ge2026-01-01".
 * @returns Parsed JSON response (Bundle or single resource).
 */
export async function fhirGet<T = unknown>(path: string): Promise<T> {
  const url = `${BFF_BASE}/api/fhir/${path.replace(/^\/+/, "")}`;
  const r = await fetch(url, {
    credentials: "same-origin",
    headers: { Accept: "application/fhir+json, application/json" },
  });
  if (r.status === 401) {
    redirectToLogin();
    throw new Error("session expired; redirecting to login");
  }
  if (!r.ok) {
    const body = await r.text().catch(() => "");
    throw new Error(`FHIR ${path} -> ${r.status}: ${body.slice(0, 240)}`);
  }
  return (await r.json()) as T;
}
