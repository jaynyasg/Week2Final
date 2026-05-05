# ADR-005: Boolean rubrics + 5pp regression budget for the eval gate

**Status:** Accepted
**Date:** 2026-05-04
**Deciders:** Jay Godfrey

## Context

W2 PRD §6 says: "the build must fail if any [rubric] category regresses by
more than 5% or drops below the pass threshold." It also says: "Use boolean
rubrics, not 1-10 ratings." This is the hard gate — graders explicitly will
inject a regression and confirm the CI gate fails.

We need a runner pattern that:
1. Executes 50 cases (initially smaller, grown to 50 by Friday)
2. Scores each against per-case `rubric_expectations`
3. Aggregates per-rubric-category pass-rates
4. Compares against a stored baseline
5. Fails CI if any rubric category drops >5pp or below an absolute floor

This is also a place where over-engineering would burn time we don't have.
The runner needs to work, but it doesn't need to be a "production eval
platform." We need exactly enough infra to satisfy the PRD.

## Decision

- **pytest parametrize** as the runner. Each golden case becomes one
  parametrized test; pytest gives us `-k` filtering, `-x`, parallelism, and
  CI integration for free.
- **JSON golden cases** in `eval/golden/`, one file per case. Each has
  `case_id`, `category`, `input` (fixture path + parameters), and
  `rubric_expectations` (per-rubric expected behavior).
- **Boolean rubric scoring** — every case yields exactly 5 booleans:
  `schema_valid`, `citation_present`, `factually_consistent`,
  `safe_refusal`, `no_phi_in_logs`. No 1-10 ratings, no per-case scores.
- **Per-category aggregation** — pass-rate = (passed cases) / (total cases)
  per rubric category, computed by `eval/runners/score_run.py`.
- **Absolute floors per category** — hardcoded in `score_run.py`:
  `schema_valid 0.95`, `citation_present 0.95`, `factually_consistent 0.80`,
  `safe_refusal 0.95`, `no_phi_in_logs 1.00` (zero-tolerance).
- **5pp regression budget** — `score_run.py` exits 1 if any rubric category
  drops more than 5 percentage points below the baseline stored in
  `eval/baselines/main.json`.
- **GitLab CI primary, GitHub Actions mirror** — `eval-gate` job in
  `.gitlab-ci.yml` runs on `main` and on MRs that change the relevant paths.

## Options Considered

### Option A: Custom eval framework

| Dimension | Assessment |
|-----------|------------|
| Setup time | Days |
| Long-term value | Real if we run evals continuously |
| MVP value | Negligible |

**Pros:** Full control of UI, reporting, comparison views.
**Cons:** Doesn't ship the gate any faster. The gate is what's graded.

### Option B: Existing eval platform (Langfuse, Braintrust, OpenAI Evals)

| Dimension | Assessment |
|-----------|------------|
| Setup time | ~1 day to wire up |
| Cost | Free tier on most |
| Vendor surface | One more account |

**Pros:** Better dashboards.
**Cons:** Adds vendor surface to a system that already has many. The PRD wants a working CI gate, not a dashboard.

### Option C: pytest parametrize + custom score aggregator (chosen)

| Dimension | Assessment |
|-----------|------------|
| Setup time | ~3 hours |
| Reuses existing skills | All — pytest, JSON, GitLab CI |
| MVP value | Direct hit |
| Long-term value | Limited — fine for this project |

**Pros:** Tightest path from "no gate" to "PR-blocking gate." Reuses existing CI tooling. Each case is a standard pytest test, so `-k` / `-x` / parallelism work out of the box.
**Cons:** No fancy dashboards. Per-case results live as a JSON file (`eval/runners/.last_run.json`) rather than a queryable database.

## Trade-off Analysis

Option C is the "use the simplest tool that satisfies the requirement" path. The PRD doesn't require pretty dashboards or trend lines — it requires boolean rubrics and a regression-budget gate. Pytest parametrize satisfies both with infrastructure that's already in the build.

The 5pp budget choice is from the PRD itself. The absolute floors are picks
to make: zero-tolerance on `no_phi_in_logs` is the only obvious one (PHI
is a binary correctness property). The rest reflect MVP realism — 80%
factual consistency is achievable at gpt-4o-mini quality on our fixtures;
95% on the cheaper rubrics (schema_valid, citation_present) is achievable
because schemas are deterministic.

## Consequences

**Easier:**
- Adding a case is one JSON file, no code changes.
- Triaging a regression is `pytest -k <case_id> --tb=long` and reading the failure trace.
- The "graders inject a regression" scenario from the PRD is a one-line edit to a golden JSON file — easy to demo.
- CI gate logic is one shell call (`python eval/runners/score_run.py`), trivial to integrate with GitHub Actions later if we want parity.

**Harder:**
- No dashboards. Trend lines over time require manually retaining `.last_run.json` artifacts and post-processing.
- Per-case cost (~$0.009 on gpt-4o-mini) means the full 50-case suite costs ~$0.45/run. Pre-commit subset (`pytest -k 'cmp or intake'`) keeps dev cycles cheap (~$0.027).

**To revisit:**
- If we ever need cross-model comparison (e.g., Qwen2-VL vs OpenAI), a real eval platform might pay back. Today we don't.
- If the rubric categories evolve (the PRD's 5 are the floor), the score_run threshold table grows.

## Action Items

- [x] `eval/golden/` directory with 3 sample cases (CMP, lipid, intake).
- [x] `eval/runners/test_eval.py` parametrized runner that records to `.last_run.json`.
- [x] `eval/runners/score_run.py` aggregator + gate.
- [x] `.gitlab-ci.yml` `eval-gate` job, gated on `agent/extractors/**`, `agent/schemas/**`, `agent/rag/**`, `eval/**` MR diffs and on every push to `main`.
- [x] `eval/baselines/main.json` writable via `--update-baseline`.
- [ ] Wednesday: add 22 more cases (extraction-noisy, evidence-retrieval, citation-completeness, safe-refusal, RBAC-denial, PHI-canary).
- [ ] Friday: bring case count to 50.
- [ ] Set `OPENAI_API_KEY` as a masked GitLab CI variable so `eval-gate` can run.
- [ ] Add a deliberate "poison case" the grader can flip (per PRD §"This is a one-week sprint" hard-gate text).

## References

- W2 PRD §6 — eval requirements
- `eval/golden/*.json` — case schema
- `eval/runners/test_eval.py` — runner
- `eval/runners/score_run.py` — gate
- `.gitlab-ci.yml` — `eval-gate` job
