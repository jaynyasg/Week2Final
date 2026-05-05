"""On-camera helper: extract a document + run a full supervisor turn against it.

Used by the demo script (deploy/docs/demo-script.md) to give the recording
a clean, narratable terminal moment that exercises the same code path as
production: attach_and_extract -> supervisor -> extractor worker ->
evidence_retriever worker -> answerer.

Output is intentionally verbose and pretty-printed so each step shows up
visibly in the recording: one line per stage, milliseconds, key counts,
and the final answer printed at the bottom.

Usage:
    PYTHONPATH=. python scripts/demo_extract_and_ask.py \
        --doc-type lab_pdf \
        --fixture agent/tests/fixtures/sample_lab_basic_metabolic.pdf \
        --question "Is the glucose result here concerning?"

Cost: ~$0.03 per run (one extraction + one retrieve + one answerer). Same
budget the live integration test uses.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


def _bar(title: str) -> None:
    print(f"\n{'=' * 72}\n  {title}\n{'=' * 72}\n")


def _step(label: str, dt_ms: float, detail: str = "") -> None:
    extra = f" -- {detail}" if detail else ""
    print(f"  [{dt_ms:>6.0f}ms]  {label}{extra}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--doc-type", choices=["lab_pdf", "intake_form"], required=True)
    parser.add_argument("--fixture", type=Path, required=True,
                        help="Path to a PDF under agent/tests/fixtures/.")
    parser.add_argument("--question", required=True,
                        help="The clinical question to ask the agent.")
    parser.add_argument("--patient-id", default="Patient/demo-runtime",
                        help="Synthetic patient id; never touches real PHI.")
    parser.add_argument("--role", default="PHYSICIAN",
                        choices=["PHYSICIAN", "NURSE", "ADMIN"])
    args = parser.parse_args(argv)

    fixture = args.fixture if args.fixture.is_absolute() else REPO_ROOT / args.fixture
    if not fixture.is_file():
        sys.stderr.write(f"fixture not found: {fixture}\n")
        return 1

    _bar(f"Demo extraction + answer  ({args.doc_type})")
    print(f"  fixture     {fixture.relative_to(REPO_ROOT)}")
    print(f"  question    {args.question!r}")
    print(f"  patient     {args.patient_id}")
    print(f"  role        {args.role}\n")

    # Lazy imports — they pull in OpenAI + LangGraph + pypdfium2 which
    # makes argparse --help slow if imported at module top.
    from agent.runtime.cas import ContentAddressedStore
    from agent.runtime.graph import build_graph
    from agent.runtime.turn_state import (
        AttachmentDescriptor,
        EvidenceChunk,
        HandoffLog,
        initial_state,
    )
    from agent.schemas import ExtractionEnvelope

    cas = ContentAddressedStore()
    graph = build_graph(cas)

    state = initial_state(
        turn_id=f"demo-{int(time.time())}",
        patient_id=args.patient_id,
        user_role=args.role,
        user_message=args.question,
        attachments=[AttachmentDescriptor(
            doc_type=args.doc_type,
            file_ref=str(fixture),
        )],
    )

    print("[step] running supervisor graph...")
    overall_t0 = time.monotonic()
    final = graph.invoke(state)
    overall_dt = (time.monotonic() - overall_t0) * 1000

    # Walk the handoff log to print a per-step trace.
    handoffs = [cas.get_as(d, HandoffLog) for d in final["handoff_digests"]]
    if handoffs:
        print(f"\n[trace] {len(handoffs)} hops, total {overall_dt:.0f}ms\n")
        for h in handoffs:
            label = f"{h.from_node:>20} -> {h.to_node:<20}"
            note = (h.note or "").strip()[:60]
            print(f"  step {h.step_id:>2}  {label}  {note}")

    # Show extraction summary if present.
    if final["extraction_digests"]:
        env = cas.get_as(final["extraction_digests"][0], ExtractionEnvelope)
        if env.doc_type == "lab_pdf":
            n_results = len(env.extraction.results)
            n_abnormal = sum(
                1 for r in env.extraction.results
                if r.abnormal_flag.value not in {"normal", "unknown"}
            )
            print(
                f"\n[extraction] doc_type=lab_pdf  results={n_results}  "
                f"abnormal={n_abnormal}  cost=${float(env.cost.total_cost_usd):.4f}"
            )
        else:
            print(
                f"\n[extraction] doc_type=intake_form  "
                f"meds={len(env.extraction.medications)}  "
                f"allergies={len(env.extraction.allergies)}  "
                f"family_history={len(env.extraction.family_history)}  "
                f"cost=${float(env.cost.total_cost_usd):.4f}"
            )

    # Show retrieval summary.
    if final["evidence_digests"]:
        chunks = [cas.get_as(d, EvidenceChunk) for d in final["evidence_digests"]]
        print(f"\n[retrieval] {len(chunks)} corpus chunks cited:")
        for c in chunks:
            print(f"  - {c.chunk_id}  ({c.section!r})")

    # Final answer.
    _bar("Answer")
    print(final["answer"] or "(no answer produced)")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
