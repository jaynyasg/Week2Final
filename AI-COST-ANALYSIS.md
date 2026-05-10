# AI cost analysis (Gauntlet deliverable)

**Last updated:** 2026-05-09
**Scope:** Clinical Co-Pilot agent (LLM + retrieval + verification + multimodal extraction stack).

All dollar amounts below come from **published vendor list prices** (with **arithmetic** for combined scenarios). Your invoice may differ (taxes, prepaid commitments, enterprise discounts, regional Render rates, actual token usage).

**Primary chat model in this repo:** [`OPENAI_CHAT_MODEL`](agent/services/openai_tool_loop.py) defaults to **`gpt-4o-mini`** when unset.

**Primary VLM (multimodal extraction) in this repo:** OpenAI **`gpt-4o-mini`** via [`agent/extractors/vlm_client.py`](agent/extractors/vlm_client.py). Qwen2-VL is a documented alternative only and is **not** wired behind a feature flag in this repo.

**Authoritative price sources (retrieved for this document):**

- **OpenAI** — Standard API rates: [OpenAI API pricing](https://openai.com/api/pricing/) and model table [Pricing (platform docs)](https://platform.openai.com/docs/pricing) (prices per **1M tokens**).
- **Render** — Service plans, disks, bandwidth: [Render pricing](https://render.com/pricing).
- **Cohere** — Rerank usage rates: [Cohere pricing](https://cohere.com/pricing).
- **Langfuse Cloud** — [Langfuse pricing](https://langfuse.com/pricing) (Hobby **$0**, Core **$29/mo**, etc.).
- **GitHub Actions** — [Billing for GitHub Actions](https://docs.github.com/en/billing/concepts/billing-for-github-actions) (public repos: **$0** for standard hosted runners within policy).

---

## 1. Example "small team" month (modeled, not an invoice)

The deployed stack is **four Render services** in `virginia` region: `clinical-copilot-4kwb` (OpenEMR, Standard), `clinical-agent-sl9y` (FastAPI agent, Starter), `clinical-chat-ui` (static-ish web service, Starter), and `clinical-copilot-db` (private MariaDB, Private Service Starter). `render.yaml` is the source of truth.

Illustrates how list prices combine. Figures are **rounded**.

| Line item | Amount (USD) | Basis |
| --- | ---: | --- |
| OpenAI **`gpt-4o-mini`** chat (Standard) | **1.92** | **8M** input + **1.2M** output tokens/month → \((8 × 0.15) + (1.2 × 0.60) = 1.20 + 0.72\) using [platform **gpt-4o-mini** row: **$0.15 / $0.60** per 1M](https://platform.openai.com/docs/pricing) |
| Render **OpenEMR** Web Service (Standard, 2 GB RAM) | **25.00** | [Render pricing](https://render.com/pricing): Standard plan ~$25/mo |
| Render **agent** Web Service (Starter, 0.5 CPU / 512 MB) | **7.00** | [Render pricing](https://render.com/pricing): Starter plan ~$7/mo |
| Render **chat-ui** Web Service (Starter) | **7.00** | Same as above |
| Render **MariaDB** Private Service (Starter) | **7.00** | [Render pricing](https://render.com/pricing): Private Service Starter ~$7/mo |
| Render disks (~6 GB total across services) | **1.50** | ~$0.25/GB-mo on Render |
| Cohere Rerank | **0.00** | Free tier: 1,000 calls/mo (this volume fits within the free tier) |
| GitHub Actions (CI) | **0.00** | **Public** repo: standard Linux minutes **$0** within [GitHub Actions billing](https://docs.github.com/en/billing/concepts/billing-for-github-actions) allowances |
| Langfuse Cloud **Hobby** | **0.00** | [Langfuse Hobby](https://langfuse.com/pricing): **$0**, 50k billable units/mo cap |
| **Example subtotal** | **~49.42** | OpenAI ~1.92 + Render 4-service stack ~47.50 + Cohere/Langfuse $0 |

The 4-service Render stack alone is **~$47.50/mo** (agent $7 + chat-ui $7 + OpenEMR $25 + db $7 + disks $1.50). Outbound bandwidth on Render includes 100 GB/mo on most plans, then **~$0.10/GB** beyond — see the same pricing page.

Note: Fly.io toml files (`fly.toml`, `fly.agent.toml`, `chat-ui/fly.toml`) remain in the repo as rollback targets only. **Render is canonical**; do not infer cost from Fly anchors.

---

## 2. OpenAI list prices used in this document (Standard tier)

From [OpenAI platform pricing — Standard](https://platform.openai.com/docs/pricing) (USD per **1M tokens**):

| Model | Input | Cached input | Output |
| --- | ---: | ---: | ---: |
| **gpt-4o-mini** | $0.15 | $0.075 | $0.60 |
| **gpt-4o** | $2.50 | $1.25 | $10.00 |

**One completion (uncached):**
\(\text{usd} = (\text{tokens\_in} / 10^6) × \text{input\_price} + (\text{tokens\_out} / 10^6) × \text{output\_price}\)

**Tool-loop note:** With [`AGENT_LLM_CSV_TOOLS=1`](agent/services/openai_tool_loop.py), each **tool round** is usually a **separate** Chat Completions call until the model emits final text (cap `_MAX_TOOL_ROUNDS = 10`). Tokens sum across rounds unless you use **cached input** ([OpenAI prompt caching](https://platform.openai.com/docs/guides/prompt-caching), **$0.075** / 1M for **gpt-4o-mini** cached). **Verification** can add one extra generate ([`MAX_VERIFY_RETRIES = 1`](agent/runtime/rgv_pipeline.py)).

**Batch API** is **−50%** on those Standard input/output rates for eligible jobs per the same pricing page.

---

## 3. Token scenarios (engineering assumptions)

Reasonable **short** clinician question + light chart context; replace with logged `usage` from OpenAI when available.

| Scenario | Completions | Total input tok | Total output tok |
| --- | ---: | ---: | ---: |
| **A — Simple reply** | 1 | 900 | 350 |
| **B — Typical tools** (two rounds) | 2 | 6,500 | 600 |
| **C — Heavy + verify retry** | 3 | 9,500 | 900 |

---

## 4. Per-turn cost at list price (Standard, uncached)

| Scenario | **gpt-4o-mini** | **gpt-4o** |
| --- | ---: | ---: |
| A | **$0.000345** | **$0.00575** |
| B | **$0.001335** | **$0.02225** |
| C | **$0.001965** | **$0.03275** |

**Mini, scenario B:** \((6500/10^6)(0.15) + (600/10^6)(0.60) = 0.001335\).

---

## 5. Monthly LLM-only rollups

Assume **22 clinical days**, **20 turns/day/clinician**, **scenario B** every turn.

| MAC | Turns/mo | **gpt-4o-mini** @ $0.001335 | **gpt-4o** @ $0.02225 |
| --- | ---: | ---: | ---: |
| 10 | 4,400 | **$5.87** | **$97.90** |
| 100 | 44,000 | **$58.74** | **$979.00** |
| 1,000 | 440,000 | **$587.40** | **$9,790.00** |

**50/50 blend** of scenarios A and B on mini: \((0.5 × 0.000345) + (0.5 × 0.001335) = 0.00084\) / turn → 44,000 turns → **~$36.96/mo** at 100 MAC.

**Behavioral evals** ([`EVAL.md`](EVAL.md)) run **mocked OpenAI** in CI: **$0** OpenAI meter on the eval gate.

---

## 6. Non-LLM infra (list-price anchors, Render)

| Item | Monthly USD | Source |
| --- | ---: | --- |
| Web Service **Starter** (0.5 CPU / 512 MB) | **~7.00** | [Render pricing](https://render.com/pricing) |
| Web Service **Standard** (1 CPU / 2 GB) — used by OpenEMR | **~25.00** | Same |
| Private Service **Starter** — used by MariaDB | **~7.00** | Same |
| Disk per GB-month | **~0.25** | Same; billed per GB-mo |
| Outbound bandwidth | **0–** | First **100 GB/mo** typically included; beyond that ~$0.10/GB |
| **Langfuse Cloud Core** (if used) | **29.00** | [Langfuse Core](https://langfuse.com/pricing) base; + graduated units beyond 100k |
| **Langfuse self-hosted** | **0.00** | Software OSS; you still pay underlying Render service + ops time ([self-hosting](https://langfuse.com/docs/deployment/self-host)) |

FHIR traffic does not bill OpenAI but affects Render egress and OpenEMR sizing.

---

## 6.5 Observability + retrieval cost anchors

| Item | List price | Source / notes |
| --- | --- | --- |
| **Cohere Rerank** | Free tier **1,000 calls/mo**, then **$1 / 1,000 calls** | [Cohere pricing](https://cohere.com/pricing). Reranker is fail-open: missing `COHERE_API_KEY` → `applied=False, reason="cohere_api_key_unset"`; SDK missing → `cohere_sdk_missing`; empty corpus → `empty_corpus`. Zero-cost runs are observable, not silent. |
| **OpenAI embeddings** (`text-embedding-3-small`) | **$0.02 / 1M tokens** | [OpenAI pricing](https://platform.openai.com/docs/pricing). Used for hybrid-retrieve embedding side. |
| **OpenAI VLM** (`gpt-4o-mini`) | $0.15 input / $0.60 output / $0.075 cached input per 1M tok | Used by `agent/extractors/vlm_client.py` for lab/intake attachment extraction. |

---

## 6.6 Cost discipline at runtime

The agent does not just model cost on paper — it **measures and surfaces it on every chat response**.

- `agent/extractors/vlm_client.py` computes per-call cost from `MODEL_PRICING` (gpt-4o-mini: $0.15 / $0.60 / $0.075 cached per 1M tokens).
- Cost is carried as `Decimal` on `ExtractionEnvelope`: `vlm_cost_usd`, `storage_cost_usd`, `total_cost_usd` ([`agent/schemas/envelope.py`](agent/schemas/envelope.py)).
- Each `/agent/chat` response includes `extraction_cost_usd` summed across attachments.
- `cost_envelope: "known"` when OpenAI returned usage; `cost_envelope: "unknown"` when not.
- **ADR-002 per-attachment budget:** **~$0.006 / lab** and **~$0.009 / intake form**.
- **Deployed smoke evidence:** the basic-metabolic fixture reported **$0.0058** on 2026-05-05 and **$0.00577** on 2026-05-07 from the live Render stack. Both well inside the ADR-002 budget.

This means you can reconcile real spend per turn against `extraction_cost_usd` without scraping vendor dashboards.

---

## 7. Tiered projections (architecture vs cost)

| MAC | Architecture note | LLM (mini, §5 @ 100 MAC) | Non-LLM anchor |
| --- | --- | ---: | --- |
| **100** | Single-region Render (4 services) | **~$59/mo** LLM + **~$47.50** Render stack | Add disks/egress |
| **1,000** | Scale-out, caching, Render Standard for agent | **~$587/mo** LLM | More Standard plans + DB tier upgrade |
| **10,000** | Routing, queues, Cohere paid tier | **~$5,874/mo** LLM at same per-clinician usage | Enterprise API / reserved capacity |

**Large-model multiplier** at equal tokens: **gpt-4o** output/input list ratio vs mini is \((10/0.6)/(2.5/0.15)\) on output-heavy workloads — roughly **~16–17×** on the scenario-B blend (use §4 columns).

---

## 8. Architectural levers (cost)

- **100 → 1K:** Prompt / system **caching** ([OpenAI cached input](https://platform.openai.com/docs/pricing) **$0.075**/1M for mini); cap tool rounds; **Batch** (−50%) for offline jobs; keep Cohere within free tier where possible.
- **1K → 10K:** Route cheap vs premium model; **Render** vertical scale (Starter → Standard → Pro) on agent; Langfuse **spend alerts** ([Langfuse docs](https://langfuse.com/docs/administration/spend-alerts)).
- **10K → 100K:** OpenAI **Scale / reserved** ([OpenAI Scale Tier](https://openai.com/api-scale-tier/)); regional inference per contract; Render Pro / dedicated.

---

## 9. Repo pointers

- **Deploy blueprint (canonical):** [`render.yaml`](render.yaml).
- **Container build:** [`deploy/Dockerfile.fly`](deploy/Dockerfile.fly) — filename retained from the Fly era; Render builds the OpenEMR image from this same Dockerfile.
- **VLM cost wiring:** [`agent/extractors/vlm_client.py`](agent/extractors/vlm_client.py), [`agent/schemas/envelope.py`](agent/schemas/envelope.py).
- **Chat response cost surfacing:** `extraction_cost_usd` on [`agent/http/schemas.py`](agent/http/schemas.py); `cost_envelope` set in [`agent/services/chat_turn.py`](agent/services/chat_turn.py).
- **Eval gate (mocked OpenAI):** [`EVAL.md`](EVAL.md) — 50 golden + 1 poison + 19 gate-logic unit tests.
- **Fly toml files** (`fly.toml`, `fly.agent.toml`, `chat-ui/fly.toml`) are kept as rollback artifacts only.
