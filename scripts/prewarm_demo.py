"""Pre-warm the deployed stack + local agent state before recording the demo.

What it does, in order:

  1. HTTP GET each Render service so dynos that have been idle for >15 min
     wake up. Render's free tier returns ~30-60s on cold start; we want
     that wait to happen NOW, not on camera.
       - clinical-copilot (OpenEMR + embedded chat-ui)
       - clinical-agent  (FastAPI agent)
       - clinical-chat-ui (standalone Vite/React)
  2. Load + embed the corpus chunks via the same code path the production
     retriever uses. Cache hits cost nothing; misses are rare since the
     cache is checked into the repo.
  3. Run one extraction against the CMP fixture. Primes the OpenAI TLS
     connection pool, validates the writer + LocalFactsStore wiring, and
     gives the operator a known-good baseline.
  4. Optional Cohere reranker probe if COHERE_API_KEY is set.

Each step prints elapsed time. Final line is "READY TO RECORD" in green
(if a TTY) so the operator has an unambiguous go-signal.

Cost: ~$0.006 to $0.009 for the warmup extraction. Embedding cache
should already be warm from corpus authoring; net cost is the
extraction + a few HTTP GETs.

Usage:
    OPENAI_API_KEY=... PYTHONPATH=. python scripts/prewarm_demo.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx


REPO_ROOT = Path(__file__).resolve().parents[1]
LAB_FIXTURE = REPO_ROOT / "agent" / "tests" / "fixtures" / "sample_lab_basic_metabolic.pdf"

DEFAULT_RENDER_URLS = [
    ("clinical-copilot",   "https://clinical-copilot-4kwb.onrender.com/"),
    ("clinical-agent",     "https://clinical-agent-sl9y.onrender.com/agent/health"),
    ("clinical-chat-ui",   "https://clinical-chat-ui.onrender.com/"),
]


# ANSI color helpers (no external dep).
def _green(s: str) -> str:
    if not sys.stdout.isatty():
        return s
    return f"\033[32m{s}\033[0m"


def _yellow(s: str) -> str:
    if not sys.stdout.isatty():
        return s
    return f"\033[33m{s}\033[0m"


def _red(s: str) -> str:
    if not sys.stdout.isatty():
        return s
    return f"\033[31m{s}\033[0m"


def _bar(title: str) -> None:
    print(f"\n{'=' * 70}\n  {title}\n{'=' * 70}")


def _step(label: str) -> None:
    print(f"\n[step] {label}")


def _ok(detail: str = "") -> None:
    print(f"  {_green('ok')} {('-> ' + detail) if detail else ''}")


def _warn(detail: str) -> None:
    print(f"  {_yellow('warn')} {detail}")


def _fail(detail: str) -> None:
    print(f"  {_red('fail')} {detail}")


# --------------------------------------------------------------------------- #
# Step 1: warm Render dynos
# --------------------------------------------------------------------------- #


def warm_render_dynos(timeout_s: float = 60.0) -> int:
    _bar("Step 1 / 4 — wake Render dynos")
    failures = 0
    with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
        for name, url in DEFAULT_RENDER_URLS:
            t0 = time.monotonic()
            try:
                resp = client.get(url)
                dt = (time.monotonic() - t0) * 1000
                ok = 200 <= resp.status_code < 500
                # 4xx is fine for our purposes (the dyno is awake and routing).
                if ok:
                    _ok(f"{name:<22} HTTP {resp.status_code} in {dt:.0f}ms")
                else:
                    _warn(f"{name:<22} HTTP {resp.status_code} in {dt:.0f}ms")
                    failures += 1
            except httpx.RequestError as exc:
                dt = (time.monotonic() - t0) * 1000
                _fail(f"{name:<22} {exc!r} after {dt:.0f}ms")
                failures += 1
    return failures


# --------------------------------------------------------------------------- #
# Step 2: warm corpus embeddings
# --------------------------------------------------------------------------- #


def warm_corpus_embeddings() -> int:
    _bar("Step 2 / 4 — load + embed corpus")
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        _warn("OPENAI_API_KEY not set; skipping (cache hits will still work)")
        return 0
    try:
        from agent.rag.corpus import load_corpus
        from agent.rag.embed import embed_texts

        chunks = load_corpus()
        _ok(f"loaded {len(chunks)} chunks")
        t0 = time.monotonic()
        embeddings = embed_texts([c.text for c in chunks])
        dt = (time.monotonic() - t0) * 1000
        _ok(f"{len(embeddings)} embeddings ready (cache-aware) in {dt:.0f}ms")
        return 0
    except Exception as exc:
        _fail(f"corpus embedding failed: {exc!r}")
        return 1


# --------------------------------------------------------------------------- #
# Step 3: warm one extraction (proves the full pipeline works)
# --------------------------------------------------------------------------- #


def warm_extraction() -> int:
    _bar("Step 3 / 4 — pre-warm extraction (gpt-4o-mini)")
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        _warn("OPENAI_API_KEY not set; skipping warmup extraction")
        return 0
    if not LAB_FIXTURE.is_file():
        _fail(f"lab fixture missing: {LAB_FIXTURE}")
        return 1
    try:
        from agent.tools.attach_and_extract import (
            _StubFhirClient,
            attach_and_extract,
        )

        t0 = time.monotonic()
        envelope, digest = attach_and_extract(
            patient_id="Patient/prewarm-demo",
            file_path=LAB_FIXTURE,
            doc_type="lab_pdf",
            fhir_client=_StubFhirClient(),  # don't actually persist warmups
        )
        dt = (time.monotonic() - t0) * 1000
        n_results = len(envelope.extraction.results)
        cost = float(envelope.cost.total_cost_usd)
        _ok(f"extracted {n_results} lab results in {dt:.0f}ms, "
            f"cost ${cost:.4f}")
        _ok(f"CAS digest: {digest[:16]}...")
        return 0
    except Exception as exc:
        _fail(f"warmup extraction raised: {exc!r}")
        return 1


# --------------------------------------------------------------------------- #
# Step 4: optional Cohere reranker probe
# --------------------------------------------------------------------------- #


def warm_cohere() -> int:
    _bar("Step 4 / 4 — Cohere reranker probe")
    if not os.environ.get("COHERE_API_KEY", "").strip():
        _warn("COHERE_API_KEY not set; retrieval will use no-rerank fallback")
        return 0
    try:
        import cohere
        client = cohere.ClientV2(api_key=os.environ["COHERE_API_KEY"])
        t0 = time.monotonic()
        resp = client.rerank(
            model="rerank-english-v3.0",
            query="warmup",
            documents=["doc one", "doc two", "doc three"],
            top_n=2,
        )
        dt = (time.monotonic() - t0) * 1000
        _ok(f"Cohere rerank responded ({len(resp.results)} results) in {dt:.0f}ms")
        return 0
    except ImportError:
        _warn("cohere SDK not installed; will use no-rerank fallback")
        return 0
    except Exception as exc:
        _warn(f"Cohere probe failed (continuing): {exc!r}")
        return 0  # don't block recording on Cohere


# --------------------------------------------------------------------------- #
# Driver
# --------------------------------------------------------------------------- #


def main() -> int:
    print(_bar("AgentForge Clinical Co-Pilot — demo prewarm"))
    overall_t0 = time.monotonic()
    failures = 0
    failures += warm_render_dynos()
    failures += warm_corpus_embeddings()
    failures += warm_extraction()
    failures += warm_cohere()
    overall_dt = time.monotonic() - overall_t0

    print()
    print("=" * 70)
    if failures == 0:
        print(_green(f"  READY TO RECORD ({overall_dt:.1f}s total)"))
    else:
        print(_red(f"  NOT READY — {failures} warmup step(s) failed"))
        print(_yellow(
            "  Recording is risky. Re-run after fixing, or accept slower"
        ))
        print(_yellow(
            "  cold-starts on camera and have backup narration prepared."
        ))
    print("=" * 70)
    return failures


if __name__ == "__main__":
    sys.exit(main())
