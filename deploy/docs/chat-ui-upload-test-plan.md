# Test plan — chat-ui attachment upload (Option B)

Manual test cases for the file-upload UX added to `chat-ui/src/App.tsx`
in the Option B wire-up (2026-05-05). Run these against the deployed
agent (`https://clinical-agent-sl9y.onrender.com`) before any demo
recording or submission tag.

## Setup

1. From `chat-ui/`:

   ```bash
   VITE_AGENT_BASE_URL=https://clinical-agent-sl9y.onrender.com npm run dev
   ```

   Vite prints `Local: http://localhost:5173/`. Open that URL.

2. In the Connection panel:
   - Patient ID: `demo-patient`
   - Auth: **Demo bypass** (assumes `AGENT_DEMO_BYPASS=1` on the agent)
   - Role: `PHYSICIAN`

3. Have these fixtures ready in your file picker:
   - `agent/tests/fixtures/sample_lab_basic_metabolic.pdf` (~50-150 KB)
   - `agent/tests/fixtures/sample_intake_form.pdf` (~50-150 KB)

## Test cases

### TC-1: single lab PDF, happy path

1. Click **Attach PDF**, select `sample_lab_basic_metabolic.pdf`.
2. Confirm the chip shows: filename, size, doc-type select pinned to "Lab PDF".
3. Type "Are any of these results abnormal?" in the message field.
4. Click **Send**.

**Expected:**
- Spinner shows "Sending..." for ~25-50 s (longer on Render cold-start).
- Conversation log shows your user message and the assistant reply.
- Assistant reply names abnormal labs with reference ranges, citing `[LAB:1]`.
- "Extracted from this turn" panel opens automatically with one row showing
  `lab_pdf` doc_type, ~10 results, 2 abnormal, cost ~$0.006.
- "Guideline citations" panel shows 1-3 chunks with chunk_id, section, "open" link.
- Attachment chip is removed (state cleared on success).

### TC-2: single intake form, happy path

1. Click **Attach PDF**, select `sample_intake_form.pdf`.
2. Change the chip's doc-type select to **Intake form**.
3. Type "What are this patient's allergies and family-history risk factors?"
4. Click **Send**.

**Expected:**
- Same flow as TC-1, but the extraction summary row shows `intake_form`,
  `n_results=0`, and non-zero `n_medications` / `n_allergies` /
  `n_family_history`. Assistant reply names the allergy + family-hx
  entries with `[INTAKE:1]` citations.

### TC-3: multiple attachments, mixed types

1. Click **Attach PDF**, select BOTH fixtures at once (Ctrl-click).
2. Confirm two chips render. Default doc-type for both is whatever the
   "Document type" select was set to when you clicked Attach.
3. Change the second chip's doc-type to **Intake form**.
4. Type "Summarize this patient — labs and intake."
5. Click **Send**.

**Expected:**
- Two extraction summary rows surface, one per attachment.
- Assistant reply weaves both into a single answer.
- Chips removed on success.

### TC-4: attachment limit

1. Try to attach 5 PDFs at once.

**Expected:**
- First 4 chips render.
- An error chip appears: "At most 4 attachments per turn."
- 5th file is silently dropped (not in chip list).

### TC-5: oversized attachment

1. Generate or find a PDF > 7 MB raw.
2. Click **Attach PDF**, select it.

**Expected:**
- Error chip: "{filename} is {size}; the per-attachment limit is 7.0 MB.
  Split or compress the PDF and try again."
- File is not added to the chip list.

### TC-6: backward-compat, no attachment

1. Type "Tell me about Maurice Bell." (no attachment).
2. Click **Send**.

**Expected:**
- Week-1 RGV scaffold response (FHIR-grounded chart conversation) flows
  as before. Attachments panel stays at "0 / 4". Extraction summaries
  and Guideline citations panels do NOT render.

### TC-7: error rollback

1. Disconnect network briefly (toggle Wi-Fi off mid-send), or use DevTools
   "Offline" mode.
2. Attach a PDF, type a message, click Send.

**Expected:**
- Error banner appears with the network failure message.
- Conversation log rolls back to its prior state (no half-recorded user message).
- Draft text and attachment chip are RESTORED, not lost — user can retry.

### TC-8: data-URL prefix rejection (defensive)

1. Open DevTools > Network, intercept the request body.
2. Hand-edit `attachments[0].content_base64` to prepend `data:application/pdf;base64,`.
3. Resend.

**Expected:**
- HTTP 422 with detail mentioning "must not include a data: URL prefix".
- The chat-ui surfaces the error in its banner.

(This is only worth running once during the demo prep dress-rehearsal —
the production code path strips the prefix before sending, so it never
fires under normal use.)

## Smoke alternative (no chat-ui needed)

For a fast pre-demo sanity check without spinning up Vite, the same
backend contract is exercised by:

```bash
bash scripts/smoke_graph_chat.sh                 # default lab PDF + question
bash scripts/smoke_graph_chat.sh --no-attach     # backward-compat baseline
```

A green smoke is a strong precondition for green chat-ui tests.

## Sign-off checklist

Before tagging any submission, confirm:

- [ ] TC-1 passes
- [ ] TC-2 passes
- [ ] TC-6 passes (regression check on Week-1 path)
- [ ] `bash scripts/smoke_graph_chat.sh` returns HTTP 200
- [ ] `bash scripts/smoke_graph_chat.sh --no-attach` returns HTTP 200
- [ ] `python -m pytest agent/tests/unit -q` is at the same passing count as before Option B (317)
- [ ] `python -m pytest agent/tests/integration/test_chat_route.py agent/tests/integration/test_chat_route_with_attachments.py -q` is 21 passing
