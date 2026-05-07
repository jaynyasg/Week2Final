import type { CSSProperties, ReactNode } from "react";
import { useEffect, useState } from "react";

type LoadState<T> =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error"; error: string }
  | { status: "data"; data: T };

interface Props<T> {
  title: string;
  patientId: string | null;
  loader: (patientId: string) => Promise<T>;
  empty: (data: T) => boolean;
  render: (data: T) => ReactNode;
  resourceLabel: string;
}

/** Generic FHIR card. Loads on patientId change, handles loading/error/empty
 *  states uniformly so each concrete card only writes its render fn. */
export function Card<T>({
  title,
  patientId,
  loader,
  empty,
  render,
  resourceLabel,
}: Props<T>): JSX.Element {
  const [state, setState] = useState<LoadState<T>>({ status: "idle" });

  useEffect(() => {
    if (!patientId) {
      setState({ status: "idle" });
      return;
    }
    let cancelled = false;
    setState({ status: "loading" });
    loader(patientId)
      .then((data) => {
        if (!cancelled) setState({ status: "data", data });
      })
      .catch((e: Error) => {
        if (!cancelled) setState({ status: "error", error: e.message });
      });
    return () => {
      cancelled = true;
    };
  }, [patientId, loader]);

  return (
    <section style={shell}>
      <h3 style={titleStyle}>{title}</h3>
      <div style={body}>{renderBody(state, empty, render, resourceLabel)}</div>
    </section>
  );
}

function renderBody<T>(
  state: LoadState<T>,
  empty: (d: T) => boolean,
  render: (d: T) => ReactNode,
  resourceLabel: string,
): ReactNode {
  switch (state.status) {
    case "idle":
      return <span style={muted}>Pick a patient to load.</span>;
    case "loading":
      return <span style={muted}>Loading {resourceLabel}…</span>;
    case "error":
      return <span style={{ color: "crimson" }}>{state.error}</span>;
    case "data":
      return empty(state.data) ? (
        <span style={muted}>No {resourceLabel} on file.</span>
      ) : (
        render(state.data)
      );
  }
}

const shell: CSSProperties = {
  border: "1px solid #d9dee5",
  borderRadius: 8,
  padding: 12,
  background: "#fff",
  display: "flex",
  flexDirection: "column",
  gap: 8,
  minHeight: 120,
};

const titleStyle: CSSProperties = {
  margin: 0,
  fontSize: "1em",
  color: "#333",
};

const body: CSSProperties = { fontSize: "0.9em", color: "#222" };

const muted: CSSProperties = { color: "#888", fontStyle: "italic" };
