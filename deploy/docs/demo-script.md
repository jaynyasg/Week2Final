# Demo video script — AgentForge Clinical Co-Pilot (Week 2)

**Target runtime:** 4:30-4:50 (margin under 5:00)
**Audience:** Gauntlet AI grader / architecture defense panel
**Recording layout:** screen split or alternating views — left half browser, right half terminal. 1080p.

---

## Pre-flight checklist (before hitting record)

1. Run `PYTHONPATH=. python scripts/prewarm_demo.py` — wait for `READY TO RECORD`.
2. Open three browser tabs, leave them in this order:
   - **Tab 1**: <https://clinical-copilot-4kwb.onrender.com/> (already logged in as admin, on the Maurice Bell patient summary)
   - **Tab 2**: <https://clinical-chat-ui.onrender.com/> with role pinned to PHYSICIAN
   - **Tab 3**: <https://github.com/.../Week2/blob/main/.planning/adr/INDEX.md> (ADR list, ready as a quick reference if anyone asks during defense)
3. Open one terminal tab, sized to the right half of the screen, in `~/OneDrive/Documents/GitLab/Week2`. `clear` it.
4. Have `agent/tests/fixtures/sample_lab_basic_metabolic.pdf` open in a viewer (preview pane) on a 4th tab — needed for the upload moment.
5. Mic check, screen-recorder framerate check, kill notifications.

---

## 0:00 - 0:25 — Hook + framing

**On screen:** static title slide (or your camera if recording presenter view) — "AgentForge Clinical Co-Pilot — Week 2 — Jay Godfrey".

**Narration:**
> "I'm Jay. This is the Week 2 build of AgentForge Clinical Co-Pilot — a clinical decision-support agent that grounds its answers in the live EHR plus uploaded documents. The PRD asks for a multi-agent system that ingests lab PDFs and intake forms, retrieves clinical guidelines, and answers questions with bounding-box citations back to source. I'll show two flows in three minutes, then walk through the architecture in one minute. Total under five."

---

## 0:25 - 1:30 — Flow 1: chart-grounded conversation (Maurice)

**Switch to Tab 2 (chat-ui).** Role dropdown shows PHYSICIAN.

**Type into chat:** `Tell me about Maurice Bell.`

**While the response renders, narrate:**
> "This is the standalone chat UI talking to a FastAPI agent on Render. The agent authenticates against OpenEMR's FHIR API, reads Maurice's patient record, and composes the answer. Note the role-aware tool tier — physicians can pull labs and meds; nurses can't see labs through the same vitals tool. That RBAC is enforced server-side in the dispatch layer, not client-side."

**When the response shows up, point at it:**
> "Demographics from FHIR `Patient`, medications from `MedicationRequest`, abnormal labs from `Observation`, allergies from `AllergyIntolerance`. Every value here was just fetched from OpenEMR — nothing cached, nothing made up."

**Type:** `What's his most recent HbA1c? Is he at ADA goal?`

**While that renders, narrate:**
> "Now this question requires both a lookup AND a clinical interpretation. The supervisor routes through the evidence retriever — that's our RAG pipeline against the ADA Standards of Care corpus — before the answerer composes a reply."

**When response renders, point at the citation:**
> "See the inline citation? That's a chunk from the ADA 2024 guideline. The retriever uses BM25 plus dense embeddings plus Cohere rerank, with a no-rerank graceful degradation if the Cohere key is unset."

---

## 1:30 - 2:50 — Flow 2: lab PDF extraction + grounded answer

**Switch to terminal (right half).**

**Run:**

```bash
QUESTION="Is the glucose result here concerning given this patient's history?" \
  bash scripts/smoke_graph_chat.sh
```

That smoke script base64-encodes the lab fixture and POSTs it to the **deployed** `/agent/chat` endpoint on Render — nothing runs locally except the curl. The deployed agent then runs `attach_and_extract` + the LangGraph supervisor + the answerer, and returns the structured response.

**While it runs (~25-30 seconds; first call after Render cold-start may add ~10s), narrate over the printed JSON sections:**
> "This pipeline opens the lab PDF, renders it to images at 200 DPI, and sends the pages to gpt-4o-mini with a strict Pydantic schema. The extractor returns one Observation per result row — glucose, sodium, potassium, the rest of the CMP — every value with a bounding box pointing to the exact pixels on the page it came from. That's our anti-hallucination contract: if the model invents a value, the bbox citation can't validate, the schema rejects, and we surface an extraction error instead of a wrong answer."

**Point at the printed `EXTRACTION SUMMARIES` block:**
> "Ten lab results extracted, two abnormal flags — Fasting Glucose 112 mg/dL [high], reference range 70-99, and Potassium 3.4 mmol/L [low], reference range 3.5-5.1. Cost $0.0058 — under the $0.006 ADR-002 budget. The supervisor sees the extraction is done, hands off to the evidence retriever, then to the answerer."

**When the `EVIDENCE CITATIONS` block prints, point at it:**
> "Three guideline chunks the answerer cited — chunk_id, section name, and source URL each as separate fields. That's the metadata-separation contract: the chat UI can render link-out cards without seeing chunk text."

**Point at the `RETRIEVAL TRACE` block (added in week2-final):**
> "And here's the retrieval pipeline laid bare in one block. Corpus size 30. BM25 sparse top-3 — different chunk ids than the dense top-3, which proves both lanes ran. Reciprocal-rank fusion at k=60 produces a third top-3. Then Cohere Rerank v3 took the top 5 fused candidates and reordered down to 3 with explicit relevance scores. Final top-3 ids printed at the bottom. Graceful degradation: if `COHERE_API_KEY` is unset this line reads `SKIPPED reason=cohere_api_key_unset` and the fused order is used directly. ADR-004."

**When the final answer prints:**
> "The answer cites the extracted glucose value with its bbox, AND cites the ADA glycemic-targets corpus chunk. Two-sided grounding."

**Switch back to chat-ui briefly, point to it:**
> "That same pipeline is what the chat UI calls when a clinician uploads a PDF in production."

---

## 2:50 - 3:40 — Flow 3: intake form extraction (different doc type)

**Stay in terminal.**

**Run:**

```bash
DOC_TYPE=intake_form \
  FIXTURE=agent/tests/fixtures/sample_intake_form.pdf \
  QUESTION="What are this patient's allergies and family-history risk factors?" \
  bash scripts/smoke_graph_chat.sh
```

Same deployed endpoint, different doc-type. The supervisor routes intake forms to the intake_extractor module rather than the lab_pdf one.

**While it runs, narrate:**
> "Same pipeline, different document type. The intake form extractor pulls demographics, chief concern, medications, allergies, and family history into a separate Pydantic schema. Notice it's not a hand-written if-else dispatcher — the supervisor classifies the document type up front and routes to the right extractor module."

**When the answer prints:**
> "Penicillin allergy with a moderate hives reaction. Family history: mother with type 2 diabetes, father with heart disease, maternal grandmother with stroke. The answer ranks risk factors by severity."

**Point at the `extraction_summaries` block in the smoke output:**
> "Every extracted fact is persisted server-side under `data/facts/{patient_id}/{turn_id}.jsonl` — that's the LocalFactsStore we ended up with after the OpenEMR write-path discovery. Each entry surfaces here as a structured row: doc_type, document_reference_id, counts of what was extracted, per-attachment cost and latency. The full envelope stays in the agent's CAS; the response carries just the digest you'd want to render in a chart UI. I'll explain the LocalFactsStore pivot in the architecture section."

---

## 3:40 - 4:30 — Architecture in 50 seconds

**Switch to a slide / whiteboard / screen-share of `W2_ARCHITECTURE.md` rendered in markdown view.**

**Narrate while pointing:**

> "Five things to know about how this is wired.
>
> **One**: LangGraph supervisor with two workers — intake_extractor and evidence_retriever — and one answerer at the leaves. The supervisor's `decide()` function is deterministic, not LLM-routed; the only LLM call in routing is a tiny clinical-concept classifier, and it short-circuits when keywords are obvious. ADR-007.
>
> **Two**: state is content-addressed pointers, not full payloads. The supervisor moves SHA-256 digests between nodes and the workers materialize from a CAS. Keeps the LangGraph state object compact and makes handoffs trivially serializable. ADR-003.
>
> **Three**: VLM is OpenAI gpt-4o-mini, not Qwen2-VL. Measured behavior at ~$0.006 per lab and ~$0.009 per intake — the live deployed smoke on 2026-05-05 came in at $0.0058 for the basic-metabolic fixture, comfortably under budget. Qwen had hallucination-on-bbox issues we couldn't burn through in week 1. ADR-002.
>
> **Four**: persistence. Original ADR-006 wanted FHIR round-trip into OpenEMR. After ten hours of probing the deployed OpenEMR I found the FHIR API is read-only on this build, system scopes get rejected at the token endpoint, and the Standard API requires a password grant that's disabled at the OAuth-server level. Rather than burn project time on OpenEMR config, I pivoted to LocalFactsStore — agent-side JSONL persistence, same `FhirClientProtocol` contract. The FHIR writer code is shipped and tested, dormant behind one env-var flag, so the day OpenEMR's writes are unblocked we round-trip again. The ADR amendment documents the discovery in detail.
>
> **Five**: eval gate. 50 golden cases, boolean rubrics across five categories, 5-percentage-point regression budget plus per-category absolute floors. Verified via 19 unit tests on the gate logic itself plus a poison-case driver that proves the gate trips when something genuinely regresses. ADR-005."

---

## 4:30 - 4:45 — Close

**Back to title slide.**

> "Code in `agent/`, ADRs in `.planning/adr/`, deployed on Render in the virginia region. Repo's tagged `week2-final`. Thanks."

**Stop recording.**

---

## Backup / contingency notes

- **If chat-ui is slow on first message** → it's a Render cold-start; the prewarm script should have caught this. If it didn't, narrate over it: "Render free tier sleeps idle dynos; the writer's exponential-backoff retry handles this in production."
- **If the extraction call errors** → don't redo the take. Open `eval/runners/.last_run.json` and narrate over a previous successful record. Mention that the eval harness IS the demo.
- **If the LLM gives a different specific number than the slide** → it's fine. The structural promise is "values come from the document with bbox citations" — exact phrasing isn't part of the contract.
- **If asked about the OpenEMR write path** in defense: route to ADR-006 + amendment. Have the file open as Tab 3.
- **Time runover**: cut the architecture beats from five to three. Keep #1 (supervisor) and #4 (LocalFactsStore pivot) — those are the strongest stories.
