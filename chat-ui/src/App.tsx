import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type KeyboardEvent,
} from "react";
import "./App.css";
import { strings } from "./strings/en";
import { CLINICIAN_WORKFLOWS, DEMO_SEED_PATIENT_ID } from "./workflows";

type ChatRow = { role: string; content: string };

type DocType = "lab_pdf" | "intake_form";

type ExtractionSummary = {
  doc_type: DocType;
  document_reference_id: string;
  n_results: number;
  n_abnormal: number;
  n_medications: number;
  n_allergies: number;
  n_family_history: number;
  cost_usd: string;
  latency_ms: number;
};

type EvidenceCitation = {
  chunk_id: string;
  section: string;
  url: string;
};

type ChatResponse = {
  assistant_message: string;
  verified: boolean;
  verification_notes: string[];
  verify_retry_count: number;
  tool_result_keys: string[];
  tool_execution_summary?: Array<Record<string, unknown>> | null;
  messages: ChatRow[];
  // Option B (graph path) — present on every response, empty when no
  // attachments were sent.
  extraction_summaries?: ExtractionSummary[];
  evidence_citations?: EvidenceCitation[];
  extraction_cost_usd?: string;
};

type SelectedAttachment = {
  // Stable key so React list reconciles cleanly when items get removed.
  id: string;
  file: File;
  doc_type: DocType;
};

const ROLES = ["PHYSICIAN", "CLINICIAN", "ADMIN"] as const;
const DOC_TYPES: ReadonlyArray<{ value: DocType; label: string }> = [
  { value: "lab_pdf", label: "Lab PDF" },
  { value: "intake_form", label: "Intake form" },
];

const MAX_ATTACHMENTS = 4;
// Match backend AGENT_MAX_BODY_BYTES (10 MB) -- but the body wraps base64 +
// other fields, so cap raw file bytes a bit lower so we don't blow up the
// request before it reaches Pydantic.
const MAX_RAW_BYTES_PER_FILE = 7 * 1024 * 1024;

type AuthMode = "openemr" | "demo" | "bearer";

const isEmbedded =
  import.meta.env.VITE_EMBEDDED === "true" || import.meta.env.VITE_EMBEDDED === "1";

function chatEndpoint(): string {
  const raw = (import.meta.env.VITE_AGENT_BASE_URL || "").trim().replace(/\/$/, "");
  if (raw) return `${raw}/agent/chat`;
  // Embedded on OpenEMR: proxy lives under /interface/ so session cookies with Path=/interface/* are sent.
  if (isEmbedded) return "/interface/clinical-agent/chat";
  return "/agent/chat";
}

function randomSession(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return `sess-${Date.now()}`;
}

function newAttachmentId(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) return crypto.randomUUID();
  return `att-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      // FileReader.readAsDataURL returns "data:<mime>;base64,<payload>"; the
      // backend rejects the prefix on purpose, so we strip everything up to
      // and including the first comma.
      const result = typeof reader.result === "string" ? reader.result : "";
      const comma = result.indexOf(",");
      if (comma < 0) {
        reject(new Error("Unexpected FileReader result (no comma in data URL)."));
        return;
      }
      resolve(result.slice(comma + 1));
    };
    reader.onerror = () =>
      reject(reader.error || new Error("FileReader failed to read attachment."));
    reader.readAsDataURL(file);
  });
}

function formatBytes(n: number): string {
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function summaryHeadline(s: ExtractionSummary): string {
  if (s.doc_type === "lab_pdf") {
    return `${s.n_results} result${s.n_results === 1 ? "" : "s"} (${s.n_abnormal} abnormal)`;
  }
  // intake_form
  const parts: string[] = [];
  if (s.n_medications) parts.push(`${s.n_medications} med${s.n_medications === 1 ? "" : "s"}`);
  if (s.n_allergies) parts.push(`${s.n_allergies} allerg${s.n_allergies === 1 ? "y" : "ies"}`);
  if (s.n_family_history)
    parts.push(`${s.n_family_history} family-hx entr${s.n_family_history === 1 ? "y" : "ies"}`);
  return parts.length ? parts.join(", ") : "no structured fields extracted";
}

function LoadingSkeleton() {
  return (
    <div className="skeleton-stack" aria-hidden="true">
      <div className="skeleton-line w-80" />
      <div className="skeleton-line w-60" />
      <div className="skeleton-line w-70" />
    </div>
  );
}

export default function App() {
  const idPrefix = useId();
  const titleId = `${idPrefix}-title`;
  const agentBaseDisplay = useMemo(() => {
    if (isEmbedded) return strings.agentBaseEmbedded;
    return import.meta.env.VITE_AGENT_BASE_URL || strings.agentBaseDevProxy;
  }, []);
  const [patientId, setPatientId] = useState("demo-patient");
  const [role, setRole] = useState<(typeof ROLES)[number]>("PHYSICIAN");
  const [authMode, setAuthMode] = useState<AuthMode>(() => (isEmbedded ? "openemr" : "demo"));
  const [bearerToken, setBearerToken] = useState("");
  const [sessionCookie, setSessionCookie] = useState("");
  const [draft, setDraft] = useState("");
  const [rows, setRows] = useState<ChatRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastMeta, setLastMeta] = useState<string | null>(null);
  const [toolSummary, setToolSummary] = useState<string | null>(null);

  // Option B: attachments awaiting send + structured fields from last response
  const [attachments, setAttachments] = useState<SelectedAttachment[]>([]);
  const [nextDocType, setNextDocType] = useState<DocType>("lab_pdf");
  // Inline attachment-area error -- separate from the top-of-page `error`
  // banner so a "too many attachments" message lands where the user just
  // clicked, not at the top of the page (TC-4 affordance fix).
  const [attachmentError, setAttachmentError] = useState<string | null>(null);
  const [extractionSummaries, setExtractionSummaries] = useState<ExtractionSummary[]>([]);
  const [evidenceCitations, setEvidenceCitations] = useState<EvidenceCitation[]>([]);
  const [extractionCostUsd, setExtractionCostUsd] = useState<string>("0");

  const [online, setOnline] = useState(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true,
  );
  const [liveStatus, setLiveStatus] = useState<string>("");
  const sessionRef = useRef(randomSession());
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const endpoint = useMemo(() => chatEndpoint(), []);

  useEffect(() => {
    const on = () => {
      setOnline(true);
      setLiveStatus(strings.onlineBanner);
    };
    const off = () => {
      setOnline(false);
      setLiveStatus(strings.offlineBanner);
    };
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);

  const onPickFiles = useCallback(
    (e: ChangeEvent<HTMLInputElement>) => {
      const picked = Array.from(e.target.files || []);
      // Reset the input so picking the same file twice in a row still fires.
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (picked.length === 0) return;
      // Clear both errors at the start of a fresh pick. Inline error is the
      // primary signal; we keep the global one in sync only when there is
      // nothing else (network errors, send failures) competing for it.
      setAttachmentError(null);
      setAttachments((prev) => {
        const next = [...prev];
        for (const f of picked) {
          if (next.length >= MAX_ATTACHMENTS) {
            setAttachmentError(strings.attachmentsTooMany.replace("{n}", String(MAX_ATTACHMENTS)));
            break;
          }
          if (f.size > MAX_RAW_BYTES_PER_FILE) {
            setAttachmentError(
              strings.attachmentTooLarge
                .replace("{name}", f.name)
                .replace("{size}", formatBytes(f.size))
                .replace("{cap}", formatBytes(MAX_RAW_BYTES_PER_FILE)),
            );
            continue;
          }
          next.push({ id: newAttachmentId(), file: f, doc_type: nextDocType });
        }
        return next;
      });
    },
    [nextDocType],
  );

  const removeAttachment = useCallback((id: string) => {
    setAttachments((prev) => prev.filter((a) => a.id !== id));
    setAttachmentError(null);
  }, []);

  const updateAttachmentDocType = useCallback((id: string, doc_type: DocType) => {
    setAttachments((prev) => prev.map((a) => (a.id === id ? { ...a, doc_type } : a)));
  }, []);

  const send = useCallback(async () => {
    const text = draft.trim();
    if (!text || loading) return;
    if (!online) {
      setError(strings.offlineBanner);
      return;
    }
    setError(null);
    setLoading(true);
    setLastMeta(null);

    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      "X-Clinical-Session-Id": sessionRef.current,
    };
    if (authMode === "demo") {
      headers["X-Agent-Demo-Role"] = role;
    } else if (authMode === "bearer") {
      const tok = bearerToken.trim();
      if (!tok) {
        setError("Bearer mode requires a non-empty Authorization value.");
        setLoading(false);
        return;
      }
      headers.Authorization = tok.startsWith("Bearer ") ? tok : `Bearer ${tok}`;
    } else if (authMode === "openemr" && !isEmbedded) {
      const ck = sessionCookie.trim();
      if (!ck) {
        setError("OpenEMR session mode requires a Cookie header value. Paste it from browser DevTools.");
        setLoading(false);
        return;
      }
      headers.Cookie = ck;
    } else if (authMode === "openemr" && isEmbedded) {
      const dc = typeof document !== "undefined" ? document.cookie.trim() : "";
      if (dc) {
        headers["X-OpenEMR-Browser-Cookies"] = dc;
      }
    }

    // Encode attachments (if any) BEFORE optimistic UI updates so a
    // FileReader failure rolls back cleanly.
    let encoded: Array<{ doc_type: DocType; filename: string; content_base64: string }> = [];
    if (attachments.length > 0) {
      try {
        encoded = await Promise.all(
          attachments.map(async (a) => ({
            doc_type: a.doc_type,
            filename: a.file.name,
            content_base64: await fileToBase64(a.file),
          })),
        );
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
        setLoading(false);
        return;
      }
    }

    const prior = rows;
    const optimistic: ChatRow[] = [...prior, { role: "user", content: text }];
    setRows(optimistic);
    setDraft("");

    const body: Record<string, unknown> = {
      patient_id: patientId.trim() || "demo-patient",
      user_message: text,
      messages: prior,
    };
    if (encoded.length > 0) body.attachments = encoded;

    try {
      const init: RequestInit = {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        credentials:
          authMode === "bearer" || (authMode === "openemr" && isEmbedded) ? "include" : "same-origin",
      };
      const res = await fetch(endpoint, init);
      const rawText = await res.text();
      let data: ChatResponse | null = null;
      try {
        data = JSON.parse(rawText) as ChatResponse;
      } catch {
        /* not json */
      }
      if (!res.ok) {
        let detail = rawText.slice(0, 480);
        try {
          const errJson = JSON.parse(rawText) as { detail?: unknown };
          if (errJson?.detail !== undefined) {
            detail = typeof errJson.detail === "string" ? errJson.detail : JSON.stringify(errJson.detail);
          }
        } catch {
          /* keep slice */
        }
        throw new Error(`${res.status} ${res.statusText} — ${detail}`);
      }
      if (!data || !Array.isArray(data.messages)) {
        throw new Error("Unexpected response shape from agent.");
      }
      setRows(data.messages);
      setLastMeta(
        `verified=${String(data.verified)} retries=${String(data.verify_retry_count)} tools=[${data.tool_result_keys.join(", ")}]`,
      );
      if (data.tool_execution_summary && data.tool_execution_summary.length > 0) {
        setToolSummary(JSON.stringify(data.tool_execution_summary, null, 2));
      } else {
        setToolSummary(null);
      }
      // Option B fields -- always present on a 200, default-empty when no
      // attachments were sent.
      setExtractionSummaries(data.extraction_summaries ?? []);
      setEvidenceCitations(data.evidence_citations ?? []);
      setExtractionCostUsd(data.extraction_cost_usd ?? "0");
      // Drop attachments after a successful turn -- they've been processed
      // and their tempfiles on the server are gone. The user can attach
      // new ones for the next turn.
      setAttachments([]);
      setAttachmentError(null);
    } catch (e) {
      setRows(prior);
      setDraft(text);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [
    attachments,
    authMode,
    bearerToken,
    draft,
    endpoint,
    loading,
    online,
    patientId,
    role,
    rows,
    sessionCookie,
  ]);

  const applyWorkflow = useCallback(
    (preset: (typeof CLINICIAN_WORKFLOWS)[number]) => {
      setPatientId(DEMO_SEED_PATIENT_ID);
      setRole(preset.role);
      setAuthMode(isEmbedded ? "openemr" : "demo");
      setDraft(preset.prompt);
      setError(null);
    },
    [isEmbedded],
  );

  const onKeyDownMessage = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        void send();
      }
    },
    [send],
  );

  return (
    <div className="app" role="application" aria-labelledby={titleId}>
      <div className="visually-hidden" aria-live="polite">
        {liveStatus}
      </div>
      {!online ? (
        <div className="offline-banner" role="status">
          {strings.offlineBanner}
        </div>
      ) : null}

      <header className="app-header">
        <h1 id={titleId}>{strings.title}</h1>
        <p>
          {strings.chatEndpointHint}{" "}
          <code style={{ color: "var(--accent)" }}>/agent/chat</code> —{" "}
          <span style={{ color: "var(--muted)" }}>
            {strings.subtitleApi}: {agentBaseDisplay}
          </span>
        </p>
      </header>

      {error ? (
        <div className="alert" role="alert" aria-live="assertive">
          <strong>{strings.errorPrefix}</strong> — {error}
        </div>
      ) : null}

      <section className="panel" aria-label={strings.connection}>
        <h2 className="panel-title">{strings.connection}</h2>
        <div className="grid grid-2">
          <label className="field">
            {strings.patientId}
            <input
              value={patientId}
              onChange={(e) => setPatientId(e.target.value)}
              autoComplete="off"
              aria-label={strings.patientId}
            />
          </label>
          {authMode === "openemr" ? (
            <div className="field" style={{ justifyContent: "flex-end", margin: 0 }}>
              <span className="key">{strings.roleFromSession}</span>
              <span style={{ color: "var(--muted)", fontSize: "0.9rem", lineHeight: 1.4 }}>
                {strings.roleFromSessionHelp}
              </span>
            </div>
          ) : (
            <label className="field">
              <span className="key">{strings.role}</span>
              <select
                value={role}
                onChange={(e) => setRole(e.target.value as (typeof ROLES)[number])}
                aria-label={strings.role}
              >
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        <div style={{ marginTop: "1rem" }}>
          <p className="panel-title" style={{ marginBottom: "0.5rem" }}>
            {strings.auth}
          </p>
          <div className="chip-group" role="radiogroup" aria-label={strings.auth}>
            <label className="chip">
              <input
                type="radio"
                name={`${idPrefix}-auth`}
                checked={authMode === "openemr"}
                onChange={() => setAuthMode("openemr")}
              />
              {strings.authOpenEmr}
            </label>
            <label className="chip">
              <input
                type="radio"
                name={`${idPrefix}-auth`}
                checked={authMode === "demo"}
                onChange={() => setAuthMode("demo")}
              />
              {strings.authDemo}
            </label>
            <label className="chip">
              <input
                type="radio"
                name={`${idPrefix}-auth`}
                checked={authMode === "bearer"}
                onChange={() => setAuthMode("bearer")}
              />
              {strings.authBearer}
            </label>
          </div>
          {authMode === "bearer" ? (
            <label className="field" style={{ marginTop: "0.85rem" }}>
              {strings.authBearerLabel}
              <textarea
                value={bearerToken}
                onChange={(e) => setBearerToken(e.target.value)}
                rows={3}
                aria-label={strings.authBearerLabel}
              />
            </label>
          ) : authMode === "openemr" && !isEmbedded ? (
            <label className="field" style={{ marginTop: "0.85rem" }}>
              {strings.authOpenEmrCookieLabel}
              <textarea
                value={sessionCookie}
                onChange={(e) => setSessionCookie(e.target.value)}
                rows={3}
                placeholder="OpenEMR=…; PHPSESSID=…; token_main=…"
                aria-label={strings.authOpenEmrCookieLabel}
              />
              <span className="meta" style={{ marginTop: "0.4rem" }}>
                {strings.authOpenEmrHelp}
              </span>
            </label>
          ) : authMode === "openemr" && isEmbedded ? (
            <p className="meta" style={{ marginTop: "0.65rem", marginBottom: 0 }}>
              Session cookies are forwarded automatically — no extra setup needed.
            </p>
          ) : (
            <p className="meta" style={{ marginTop: "0.65rem", marginBottom: 0 }}>
              {strings.authDemoHelp}
            </p>
          )}
        </div>
      </section>

      <section className="panel" aria-label={strings.workflows}>
        <h2 className="panel-title">{strings.workflows}</h2>
        <p className="meta" style={{ marginTop: 0, marginBottom: "0.85rem" }}>
          {strings.workflowsHelp}
        </p>
        <div className="workflow-grid" role="list">
          {CLINICIAN_WORKFLOWS.map((w) => (
            <button
              key={w.id}
              type="button"
              className="btn btn-workflow"
              onClick={() => applyWorkflow(w)}
              aria-label={`${strings.workflowApply}: ${w.title}`}
            >
              <span className="workflow-title">{w.title}</span>
              <span className="workflow-role">{w.role}</span>
            </button>
          ))}
        </div>
      </section>

      <section className="panel" aria-label={strings.conversation}>
        <h2 className="panel-title">{strings.conversation}</h2>
        <div
          className="messages"
          role="log"
          aria-label={strings.conversation}
          aria-busy={loading}
        >
          {rows.length === 0 && !loading ? (
            <div className="empty-hint">{strings.emptyHint}</div>
          ) : (
            <>
              {rows.map((m, i) => (
                <div
                  key={`${i}-${m.role}`}
                  className={`msg ${m.role === "user" ? "user" : "assistant"}`}
                  role="article"
                  aria-label={`${m.role} message`}
                >
                  <div className="role">{m.role}</div>
                  <div className="body">{m.content}</div>
                </div>
              ))}
              {loading ? (
                <div className="loading-inline" aria-label={strings.loadingConversation}>
                  <LoadingSkeleton />
                </div>
              ) : null}
            </>
          )}
        </div>
        {lastMeta ? <div className="meta">{lastMeta}</div> : null}

        {extractionSummaries.length > 0 ? (
          <details className="tool-trace" open>
            <summary>
              {strings.extractedSummaryHeading} ({extractionSummaries.length}) — {strings.extractionCost}: ${extractionCostUsd}
            </summary>
            <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.1rem", lineHeight: 1.55 }}>
              {extractionSummaries.map((s) => (
                <li key={s.document_reference_id}>
                  <strong>{s.doc_type}</strong>
                  {" — "}
                  <code style={{ color: "var(--accent)" }}>{s.document_reference_id}</code>
                  {" — "}
                  {summaryHeadline(s)}
                  {" — "}
                  <span style={{ color: "var(--muted)" }}>
                    ${s.cost_usd}, {s.latency_ms} ms
                  </span>
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        {evidenceCitations.length > 0 ? (
          <details className="tool-trace" open>
            <summary>
              {strings.citationsHeading} ({evidenceCitations.length})
            </summary>
            <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.1rem", lineHeight: 1.55 }}>
              {evidenceCitations.map((c) => (
                <li key={c.chunk_id}>
                  <code style={{ color: "var(--accent)" }}>{c.chunk_id}</code> — {c.section}
                  {" — "}
                  <a
                    href={c.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{ color: "var(--accent)" }}
                  >
                    {strings.citationOpen}
                  </a>
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        {toolSummary ? (
          <details className="tool-trace">
            <summary>{strings.toolSummary}</summary>
            <pre className="tool-trace-pre">{toolSummary}</pre>
          </details>
        ) : null}

        {/* ── Attachments selector (Option B) ──────────────────────────── */}
        <div className="grid" style={{ marginTop: "1rem" }}>
          <div className="field" style={{ gap: "0.5rem" }}>
            <span className="key">
              {strings.attachmentsLabel} ({attachments.length} / {MAX_ATTACHMENTS})
            </span>
            <div className="row" style={{ gap: "0.6rem", flexWrap: "wrap" }}>
              <label className="field" style={{ margin: 0, minWidth: "10rem" }}>
                <span className="key" style={{ fontSize: "0.85rem" }}>
                  {strings.attachmentDocType}
                </span>
                <select
                  value={nextDocType}
                  onChange={(e) => setNextDocType(e.target.value as DocType)}
                  aria-label={strings.attachmentDocType}
                  disabled={loading}
                >
                  {DOC_TYPES.map((d) => (
                    <option key={d.value} value={d.value}>
                      {d.label}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                className="btn btn-workflow"
                onClick={() => fileInputRef.current?.click()}
                disabled={loading || attachments.length >= MAX_ATTACHMENTS}
                aria-label={strings.attachmentAdd}
                style={{ alignSelf: "flex-end" }}
              >
                {strings.attachmentAdd}
              </button>
              <input
                ref={fileInputRef}
                type="file"
                accept="application/pdf,.pdf"
                multiple
                onChange={onPickFiles}
                style={{ display: "none" }}
                aria-hidden="true"
              />
            </div>
            {attachmentError ? (
              <div
                className="alert"
                role="alert"
                aria-live="polite"
                style={{ marginTop: "0.5rem", marginBottom: 0 }}
              >
                <strong>{strings.errorPrefix}</strong> — {attachmentError}
              </div>
            ) : null}
            {attachments.length > 0 ? (
              <ul
                style={{
                  margin: "0.5rem 0 0",
                  paddingLeft: 0,
                  listStyle: "none",
                  display: "flex",
                  flexDirection: "column",
                  gap: "0.35rem",
                }}
              >
                {attachments.map((a) => (
                  <li
                    key={a.id}
                    className="row"
                    style={{
                      gap: "0.5rem",
                      alignItems: "center",
                      flexWrap: "wrap",
                      fontSize: "0.92rem",
                    }}
                  >
                    <span style={{ flex: "1 1 14rem", minWidth: 0 }}>
                      <code style={{ color: "var(--accent)" }}>{a.file.name}</code>{" "}
                      <span style={{ color: "var(--muted)" }}>({formatBytes(a.file.size)})</span>
                    </span>
                    <select
                      value={a.doc_type}
                      onChange={(e) => updateAttachmentDocType(a.id, e.target.value as DocType)}
                      aria-label={`${strings.attachmentDocType} for ${a.file.name}`}
                      disabled={loading}
                    >
                      {DOC_TYPES.map((d) => (
                        <option key={d.value} value={d.value}>
                          {d.label}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className="btn"
                      onClick={() => removeAttachment(a.id)}
                      disabled={loading}
                      aria-label={`${strings.attachmentRemove}: ${a.file.name}`}
                      style={{ padding: "0.3rem 0.7rem" }}
                    >
                      {strings.attachmentRemove}
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <span className="meta">{strings.attachmentEmptyHint}</span>
            )}
          </div>
        </div>

        <div className="grid" style={{ marginTop: "1rem" }}>
          <label className="field">
            {strings.messageLabel}
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onKeyDownMessage}
              rows={3}
              disabled={loading}
              aria-label={strings.messageLabel}
            />
          </label>
        </div>
        <div className="row" style={{ marginTop: "0.85rem" }}>
          <button
            type="button"
            className="btn"
            disabled={loading || !draft.trim() || !online}
            onClick={() => void send()}
            aria-busy={loading}
            aria-label={loading ? strings.sending : strings.send}
          >
            {loading ? strings.sending : strings.send}
          </button>
        </div>
      </section>
    </div>
  );
}
