import type { CSSProperties } from "react";

interface Props {
  /** Human-readable patient name shown in the open-chart prompt. */
  patientName?: string;
}

/** R12 hybrid: links from migrated islands back into legacy OpenEMR.
 *  R15 honest behavior: legacy routes use OpenEMR's numeric `pid`, not the
 *  FHIR `Patient.id` UUID. We don't carry that translation in the SPA, so
 *  links land on legacy main screens / pickers; the user re-selects the
 *  patient there. The OpenEMR session is the same one established by OIDC
 *  login (same domain, browser-managed cookie), so no second login is
 *  expected. See migration.md "Hybrid navigation & session" section for
 *  the full session-bridging notes.
 */
export function LegacyNavCard({ patientName }: Props): JSX.Element {
  const links: Array<{ label: string; href: string; note?: string }> = [
    {
      label: "Open OpenEMR main screen",
      href: `${OPENEMR_BASE}/interface/main/main_screen.php?site=${OPENEMR_SITE}`,
      note: patientName
        ? `Then search for "${patientName}" in the patient finder.`
        : "Then pick the patient from the finder.",
    },
    {
      label: "Patient finder (dynamic)",
      href: `${OPENEMR_BASE}/interface/main/finder/dynamic_finder.php?site=${OPENEMR_SITE}`,
    },
    {
      label: "Calendar / scheduling",
      href: `${OPENEMR_BASE}/interface/main/calendar/index.php?site=${OPENEMR_SITE}`,
      note: "Use to create on-call appointments (F1 handoff target — see U5).",
    },
    {
      label: "Administration",
      href: `${OPENEMR_BASE}/interface/main/main_info.php?site=${OPENEMR_SITE}`,
    },
  ];

  return (
    <section style={shell}>
      <h3 style={titleStyle}>Open in Legacy OpenEMR</h3>
      <p style={note}>
        Hybrid coexistence per R12. Legacy pages use a separate{" "}
        <code>pid</code> identifier than the FHIR <code>Patient.id</code> the
        SPA carries, so links land on OpenEMR main screens; re-select the
        patient there. Same browser session — no second login expected.
      </p>
      <ul style={list}>
        {links.map((l) => (
          <li key={l.href} style={row}>
            <a
              href={l.href}
              target="_blank"
              rel="noopener noreferrer"
              style={linkStyle}
            >
              {l.label} ↗
            </a>
            {l.note && <span style={noteInline}>{l.note}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

const OPENEMR_BASE = "https://clinical-copilot-4kwb.onrender.com";
const OPENEMR_SITE =
  (import.meta as { env?: { VITE_OPENEMR_SITE?: string } }).env
    ?.VITE_OPENEMR_SITE || "default";

const shell: CSSProperties = {
  border: "1px solid #d9dee5",
  borderRadius: 8,
  padding: 12,
  background: "#fff",
  display: "flex",
  flexDirection: "column",
  gap: 8,
};

const titleStyle: CSSProperties = {
  margin: 0,
  fontSize: "1em",
  color: "#333",
};

const note: CSSProperties = {
  margin: 0,
  fontSize: "0.85em",
  color: "#666",
  lineHeight: 1.4,
};

const list: CSSProperties = {
  listStyle: "none",
  margin: 0,
  padding: 0,
  display: "flex",
  flexDirection: "column",
  gap: 6,
};

const row: CSSProperties = {
  display: "flex",
  flexDirection: "column",
  gap: 1,
};

const linkStyle: CSSProperties = {
  color: "#1a73e8",
  textDecoration: "none",
  fontWeight: 500,
  fontSize: "0.95em",
};

const noteInline: CSSProperties = {
  color: "#666",
  fontSize: "0.8em",
  fontStyle: "italic",
};
