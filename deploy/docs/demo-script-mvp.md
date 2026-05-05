# Demo video script — MVP submission

Companion to `demo-script.md` (Thursday Early Submission). This one is
scoped to the **Wed MVP gate** contract from the W2 PRD §2:

> "Lab PDF + intake form ingestion + first evidence retrieval working
>  end-to-end."

That's a tighter promise than Thursday's full supervisor-plus-workers
story. This script honors the smaller scope — three working demos in
under four minutes, with one minute reserved for honest "what's MVP vs
what's coming Thursday" framing at the end.

**Target runtime:** 3:45-4:15 (margin under 5:00)
**Audience:** Gauntlet AI grader, MVP-checkpoint review
**Recording layout:** screen split, terminal on right, browser on left
when needed. 1080p.

---

## Pre-flight checklist

Same `scripts/prewarm_demo.py` as the Thursday script. Wait for
`READY TO RECORD`. Then:

1. Browser tabs:
   - **Tab 1:** <https://clinical-copilot-4kwb.onrender.com/> (logged in;
     leave on the login redirect or the seeded patient list — we won't
     interact with it on camera, it's there to prove the deploy is live)
   - **Tab 2:** code editor open to `agent/tools/attach_and_extract.py`
     (used in the architecture moment)
2. Terminal sized to most of the screen (not split — we want the
   extractor output to be readable). Working directory is the repo
   root. Run `clear`.
3. Have `agent/tests/fixtures/sample_lab_basic_metabolic.pdf` open in a
   PDF viewer so you can briefly cut to it if asked.

Mic check, kill notifications, set screen recorder to 1080p / 30fps.

---

## 0:00 - 0:30 — Frame the MVP scope

**On screen:** title slide — "AgentForge Clinical Co-Pilot — MVP
submission — Jay Godfrey".

**Narration:**
> "I'm Jay. This is the MVP submission for AgentForge Clinical Co-Pilot.
> Three things to demonstrate per the PRD's MVP gate: lab PDF
> ingestion, intake form ingestion, and first evidence retrieval
> working end-to-end. Three demos in under four minutes, then I'll
> close with what's still in progress for Thursday's Early Submission."

---

## 0:30 - 1:30 — Demo 1: lab PDF ingestion

**Switch to terminal.**

**Run:**

```bash
QUESTION="Is the glucose concerning?" \
  bash scripts/smoke_graph_chat.sh
```

Smoke script base64-encodes the fixture and POSTs to the **deployed** `/agent/chat` on Render. The deployed agent runs the full pipeline: PDF render -> VLM extraction -> RAG retrieval -> answerer composition.

**While it runs (~25 seconds; +~10s for Render cold-start on the first call), narrate over the printed sections:**
> "Pipeline opens the PDF, renders pages to images at 200 DPI, sends
> them to gpt-4o-mini with a strict Pydantic schema. The extractor
> returns one structured Observation per result row — every value
> carries a bounding-box citation pointing to the exact pixel region
> on the page it came from."

**As the trace prints — point at the `EXTRACTION SUMMARIES` block:**
> "Ten lab results extracted, two abnormal — Fasting Glucose 112 high
> (reference 70-99), Potassium 3.4 low (reference 3.5-5.1). Strict
> schema rejects any malformed VLM output as an `ExtractionError`
> rather than a wrong answer."

**As the final answer prints — pause, then:**
> "Cost on this run: $0.0058 — within the $0.006 ADR-002 budget for a
> single lab extraction. The ground truth this answer cites is the
> extraction itself — every clinical claim is anchored to a value the
> document actually contains, with the abnormal-flag and reference range
> printed alongside."

---

## 1:30 - 2:20 — Demo 2: intake form ingestion

**Stay in terminal. Run:**

```bash
DOC_TYPE=intake_form \
  FIXTURE=agent/tests/fixtures/sample_intake_form.pdf \
  QUESTION="What are this patient's allergies and family-history risk factors?" \
  bash scripts/smoke_graph_chat.sh
```

Same deployed endpoint, different doc-type. Supervisor routes intake forms to a different extractor schema -- demographics, chief concern, medications, allergies, family history.

**While it runs, narrate:**
> "Same pipeline, different document type. Intake form extractor pulls
> demographics, chief concern, medications, allergies, and family
> history into a different Pydantic schema. Note that the extractor
> module dispatch is decided up front — there's no tool-calling LLM
> guessing which extractor to use."

**As the answer prints, briefly point:**
> "Penicillin allergy with moderate hives. Family history: type 2
> diabetes maternal side, heart disease paternal side, stroke
> grandparent. The structured extraction is the audit trail; the
> answer composition reads from it."

---

## 2:20 - 3:20 — Demo 3: first evidence retrieval

**Stay in terminal. Run:**

```bash
PYTHONPATH=. python scripts/verify_corpus_retrieval.py | tail -20
```

**While it runs, narrate:**
> "Third piece is retrieval. We have thirty corpus chunks paraphrased
> from canonical clinical guidelines — ADA Standards of Care, AHA-ACC
> cholesterol guideline, AASLD hepatic injury, USPSTF screening,
> Beers criteria — every chunk carries source URL and license note.
> Retrieval is BM25 sparse plus dense embeddings plus optional
> Cohere rerank, with a no-rerank fallback so dev and CI don't
> require the Cohere key."

**As the recall summary prints:**
> "Twelve representative clinical queries: HbA1c targets, hypothyroid
> labs, hepatic injury patterns, anemia workup, statin initiation,
> polypharmacy. BM25 alone hits the right chunk in the top three for
> every query — twelve of twelve, a hundred percent recall at three.
> Hybrid retrieval and rerank only improve from there."

**Optional: switch back to terminal demo 1's output, point at the
retrieval citation in the answer:**
> "And tying it back: the answer to the lab question we asked earlier
> already cited an ADA glycemic-targets chunk inline. That's the
> retrieval working end-to-end through the pipeline, not a separate
> system."

---

## 3:20 - 3:50 — Architecture in 30 seconds (what's MVP, what's coming)

**Switch to editor showing `agent/tools/attach_and_extract.py`.**

**Narrate, scrolling briefly:**
> "Architecturally what's shipped for MVP: the `attach_and_extract`
> orchestrator plus the two extractor modules plus the RAG pipeline.
> The `FhirClientProtocol` interface here is the contract for fact
> persistence. Default backend is `LocalFactsStore` — agent-side JSONL
> per patient and turn. The OpenEMR FHIR writer is shipped behind a
> single env-var flag for the day OpenEMR's writes are unblocked, but
> on this build the FHIR API is read-only and Standard API requires a
> grant type that's disabled at the OAuth-server level. ADR-006
> documents the discovery."

**Brief pause, then:**
> "What's coming Thursday: the full LangGraph supervisor with two
> workers and an answerer node, fifty golden eval cases with a
> PR-blocking CI gate, and a poison-case canary that proves the gate
> trips when something genuinely regresses. Today's MVP is the
> ingestion plus retrieval contract; Thursday is the multi-agent
> orchestration and quality bar around it."

---

## 3:50 - 4:00 — Close

**Back to title slide.**

> "Code in `agent/`, ADRs in `.planning/adr/`, deployed on Render in
> the virginia region. Repo tagged `mvp-submission`. Thanks."

**Stop recording.**

---

## Key differences from `demo-script.md` (Thursday)

| Beat | This MVP script | Thursday script |
|------|-----------------|-----------------|
| Chat-UI Maurice flow | omitted | shown (FHIR-read demo) |
| Lab extraction | terminal demo, focused | terminal demo + chart followup |
| Intake extraction | terminal demo | terminal demo |
| Retrieval | dedicated demo with verify_corpus_retrieval | shown inline through chat-ui |
| Multi-agent supervisor | mentioned as "coming Thursday" | core 50-second beat |
| Eval gate / poison case | not mentioned | core architecture beat |
| LocalFactsStore pivot | one-sentence mention | one of two strongest beats |
| Total runtime | ~3:50 | ~4:45 |

**When to use which:**
- **MVP submission:** use this script. Frames scope honestly. Doesn't
  oversell what isn't yet in place.
- **Thursday Early Submission:** use `demo-script.md`. Full architecture
  story, eval-gate evidence, and the OpenEMR write-path discovery beat.
- **Sunday Final Submission:** likely a polish pass on the Thursday
  script. Keep this MVP one in the repo as evidence of the milestone-by-
  milestone progression.

---

## Backup / contingency notes

- **If the MVP scope question comes up in defense:** the PRD §2 is
  explicit — "lab PDF + intake form ingestion + first evidence
  retrieval." This script demonstrates exactly those three. The
  multi-agent supervisor, full eval set, and CI gate are Thursday-gate
  items, not MVP items. Don't apologize for not showing them; route to
  Thursday's script.
- **If asked "where's the chat UI?":** the chat UI is deployed (Tab 1)
  but Week 2's MVP focuses on the ingestion + retrieval contract that
  the agent backend exposes. Thursday's script demonstrates the chat
  UI flow end-to-end.
- **If extraction prints something unexpected:** the structural promise
  is "values come from the document with bbox citations and pass strict
  schema validation." Exact text varies; the contract doesn't.
- **Time runover:** cut the architecture beat to one sentence:
  "MVP is ingestion + retrieval shipped, supervisor + eval gate land
  Thursday." Keeps under five minutes guaranteed.
