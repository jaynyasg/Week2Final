/**
 * UI copy (English). Swap this module later for a real i18n loader if needed.
 */
export const strings = {
  title: "Clinical Co-Pilot",
  subtitleApi: "API",
  chatEndpointHint: "Minimal chat against",
  connection: "Connection",
  patientId: "Patient ID",
  role: "Role",
  roleFromSession: "Role",
  roleFromSessionHelp:
    "Taken from your OpenEMR session (cookie) when the agent validates it against OpenEMR.",
  auth: "Auth",
  authOpenEmr: "OpenEMR session",
  authDemo: "Demo bypass",
  authBearer: "Bearer token",
  authDemoHelp: "Sends X-Agent-Demo-Role. Requires AGENT_DEMO_BYPASS=1 on the agent.",
  authBearerLabel: "Authorization (paste raw token or full Bearer …)",
  authOpenEmrHelp:
    "Paste the Cookie header from a logged-in OpenEMR browser session (DevTools → Network → any request to OpenEMR → copy Cookie header value). The agent forwards it to OpenEMR to resolve your role (session probe on the Fly image).",
  authOpenEmrCookieLabel: "Cookie header (paste from DevTools)",
  conversation: "Conversation",
  emptyHint: "Send a message to start. Session id is fixed until you refresh.",
  messageLabel: "Message",
  send: "Send",
  sending: "Sending…",
  errorPrefix: "Error",
  offlineBanner: "You appear to be offline — messages cannot reach the agent until connectivity returns.",
  onlineBanner: "Back online.",
  loadingConversation: "Loading response…",
  agentBaseEmbedded:
    "same origin → /interface/clinical-agent → Apache /agent → Fly agent (6PN)",
  agentBaseDevProxy: "(same origin — Vite dev proxy)",
  workflows: "Demo workflows",
  workflowsHelp:
    "One-click prompts for the synthetic seed patient (see deploy/CLINICIAN-WORKFLOWS.md). Uses demo role + patient ID; send after reviewing the draft.",
  workflowApply: "Load prompt",
  toolSummary: "Tool trace (structured)",

  // Option B (2026-05-05): attachments + structured-extraction display
  attachmentsLabel: "Attachments",
  attachmentDocType: "Document type",
  attachmentAdd: "Attach PDF",
  attachmentRemove: "Remove",
  attachmentEmptyHint:
    "Optional: attach lab PDFs or intake forms (max 4, ~7 MB each) and the agent will extract structured facts and ground its answer.",
  attachmentsTooMany: "At most {n} attachments per turn.",
  attachmentTooLarge:
    "{name} is {size}; the per-attachment limit is {cap}. Split or compress the PDF and try again.",
  extractedSummaryHeading: "Extracted from this turn",
  extractionCost: "Extraction cost",
  citationsHeading: "Guideline citations",
  citationOpen: "open",
} as const;
