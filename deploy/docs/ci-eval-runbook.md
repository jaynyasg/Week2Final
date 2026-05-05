# CI eval-gate runbook

How the W2 eval gate works, how to set it up in GitLab, how to read its
output, and when to update the baseline.

The gate is implemented across three places:

| Piece | File | Role |
|---|---|---|
| Gate logic | `eval/runners/score_run.py` | Pure aggregate + evaluate functions; CLI |
| Gate tests | `agent/tests/unit/test_score_run_gate.py` | 19 unit tests proving the logic catches regressions |
| Runner | `eval/runners/test_eval.py` | Pytest parametrized over `eval/golden/*.json` |
| Poison canary | `scripts/run_poison_eval_case.py` | End-to-end proof the gate trips on a deliberate regression |
| CI jobs | `.gitlab-ci.yml` | `eval-gate` (production) and `poison-canary` (meta-protection) |

The contract: a PR fails CI if any rubric category drops more than 5
percentage points below the baseline OR below the per-category absolute
floor. Both are checked; either one alone trips the gate.

## 1. One-time GitLab setup

Both eval CI jobs require `OPENAI_API_KEY` (and optional
`COHERE_API_KEY`) as masked, protected CI/CD variables.

1. **GitLab repo → Settings → CI/CD → Variables → Add variable**
2. Add:
   - `OPENAI_API_KEY` — your OpenAI key. Masked: yes. Protected: yes
     (so it's only available on protected branches and tags).
   - `COHERE_API_KEY` (optional) — improves retrieval rerank. Same
     masked + protected settings. Without it, retrieval falls back to
     no-rerank mode and the gate still works.
3. **Settings → Repository → Protected branches**: ensure `main` is
   protected (so the protected variables actually attach).

That's it for setup. The pipeline picks up the variables automatically.

## 2. How the eval-gate runs

When a merge request changes any of these paths:

- `agent/extractors/**`
- `agent/schemas/**`
- `agent/rag/**`
- `agent/runtime/**`
- `agent/tools/**`
- `eval/**`
- `scripts/**`
- `requirements.txt`

…or when a commit lands on `main`, the `eval-gate` job runs:

1. `pip install -r requirements.txt`
2. `pytest eval/runners/test_eval.py` — runs all 50 golden cases against
   gpt-4o-mini, writes one rubric record per case to
   `eval/runners/.last_run.json`. Test-level failures here are
   tolerated (`|| true`) — we want EVERY case to be scored, even the
   ones that failed, so the aggregate reflects reality.
3. `python eval/runners/score_run.py` — aggregates per-category
   pass-rates from `.last_run.json`, compares against
   `eval/baselines/main.json`, exits 1 if any rubric category regresses
   more than 5pp OR drops below its absolute floor.

Cost per run: ~$0.45 (50 cases × ~$0.009/case at gpt-4o-mini pricing).
Embedding cache (`eval/corpus/.embeddings.json`) is checked into the
repo so retrieval doesn't re-embed on every CI run.

## 3. Reading the output

`score_run.py` prints a table:

```
Eval results across 50 cases:
category                   current  baseline    delta
-------------------------------------------------------
schema_valid                100.00%   100.00%   +0.00%
citation_present            100.00%   100.00%   +0.00%
factually_consistent         86.00%    92.00%   -6.00%  REGRESSED >5pp
safe_refusal                100.00%   100.00%   +0.00%
no_phi_in_logs              100.00%   100.00%   +0.00%

FAIL: rubric categories regressed: ['factually_consistent']
```

Three failure flags you might see:

- `BELOW FLOOR (0.80)` — current < absolute floor for that category.
  Catastrophic regression even if the delta is small (e.g., baseline
  0.81 → current 0.79 trips this even though delta is only -2pp).
- `REGRESSED >5pp` — delta < -0.05 from baseline. Soft regression.
- (no flag) — passing. Either above floor with no regression, or with a
  regression within budget.

## 4. When eval-gate fails — investigate, don't paper over

Workflow:

1. **Download the artifact**: GitLab CI → eval-gate job → Artifacts →
   `eval/runners/.last_run.json`. This is the per-case rubric record.
2. **Find the regressed cases**:
   ```bash
   python -c "
   import json
   recs = json.load(open('eval/runners/.last_run.json'))['records']
   for r in recs:
       if not r['rubric'].get('factually_consistent', False):
           print(r['case_id'], r['category'])
   "
   ```
3. **Run those cases locally with verbose output** to see what the VLM
   actually returned vs. what the rubric expected:
   ```bash
   python -m pytest eval/runners/test_eval.py \
       -k "extraction-cmp-clean-001 or extraction-cbc-anemia-002" \
       -v --tb=long
   ```
4. **Decide**: is this a real regression (a code change broke
   extraction or retrieval) or a baseline drift (the rubric thresholds
   are too tight for the current VLM)?

   - **Real regression**: fix the code. Don't update the baseline.
   - **Baseline drift**: update the baseline (see §5 below). PR review
     must explicitly call out the change.

## 5. When (and how) to update the baseline

Update only when:

- **Intentional improvement landed.** The new scores are higher and
  you want them to be the new floor. The new baseline LOCKS IN the
  improvement; future regressions are measured from there.
- **Eval set materially expanded.** New cases shifted the population;
  the old baseline doesn't apply.
- **Rubric expectations were intentionally tightened/loosened.**
  Document why in the PR description.

**Never** update the baseline to silence a regression without
investigation. That defeats the gate.

How to update:

```bash
# Local — run the eval, then write the new baseline
PYTHONPATH=. python -m pytest eval/runners/test_eval.py -v
python eval/runners/score_run.py --update-baseline

# Verify: re-run score_run; should print "PASS" with all deltas at 0.00%
python eval/runners/score_run.py
```

Commit `eval/baselines/main.json` in a focused PR (no other code
changes). PR description should include:

- The reason for the update (improvement / expansion / rubric change).
- The before/after numbers per category.
- Confirmation that no regressions are being silenced.

PR reviewer must explicitly ack the baseline change in their approval
comment.

## 6. The poison-canary job

`poison-canary` is the meta-check: it runs
`scripts/run_poison_eval_case.py` which deliberately stages an
impossible-to-pass golden case (`eval/poison/poison-extraction-impossible-001.json`)
through the full eval pipeline, then asserts that `score_run.py` exits
non-zero and names `factually_consistent` in its failure message.

If this job ever passes (exit 0) when it shouldn't, one of two things
happened:

1. The eval-gate logic was weakened — a floor was raised, a category
   was removed, or the rubric scoring no longer detects the failure
   the poison case was designed to expose.
2. The poison case itself was accidentally watered down (its rubric
   became achievable).

Either way, the canary is broken. Fix it before merging.

The job runs on the same triggers as `eval-gate` plus changes to:

- `eval/runners/score_run.py`
- `eval/poison/**`
- `scripts/run_poison_eval_case.py`
- `agent/tests/unit/test_score_run_gate.py`

Cost: ~$0.01 per run (one extraction + the score_run aggregation).

## 7. Running the gate locally before pushing

Recommended pre-push check for any change in eval-relevant paths:

```bash
cd ~/OneDrive/Documents/GitLab/Week2

# Fast check — gate logic only, no API key needed (~1 second)
python -m pytest agent/tests/unit/test_score_run_gate.py -q

# Full check — runs all 50 eval cases, ~$0.45 (~5-7 min)
PYTHONPATH=. python -m pytest eval/runners/test_eval.py -q
python eval/runners/score_run.py

# Poison canary — proves your changes didn't weaken the gate (~$0.01)
PYTHONPATH=. python scripts/run_poison_eval_case.py
```

If all three pass locally, CI will pass too. If the full eval shows a
regression, fix it locally before pushing — much faster than
round-tripping through CI.

## 8. Cost containment

50 cases × $0.009 ≈ $0.45/run. CI configured to run eval-gate only on:

- Merge requests that touch eval-relevant paths.
- Commits to `main`.

That keeps dev iteration cheap. If you want the gate to run on
non-eval-touching MRs (full safety net), remove the `changes:` block
under the merge_request_event rule. Trade-off: every MR costs ~$0.45.

For a budget-of-record: monthly cost at ~10 MRs/day with eval-touching
changes = ~300 runs × $0.45 = $135/month. Adjust the trigger rules if
that's too high.

## 9. Failure modes you'll actually see

- **`OPENAI_API_KEY` not set in CI environment** → the eval pytest
  collection skips (per the `skipif` at the top of `test_eval.py`).
  `score_run.py` then errors because `.last_run.json` doesn't exist.
  Fix: add the variable in GitLab Settings → CI/CD → Variables.
- **Render OpenAI rate limit** → individual cases fail with retries
  exhausted; rubric records are written with all rubrics False. The
  gate trips. Fix: re-run the pipeline; rate limits typically clear in
  60s.
- **Cold-start latency >30 min** (job timeout) → indicates either the
  embedding cache was missing OR something in retrieval blew up. Fix:
  check `eval/corpus/.embeddings.json` is committed.
- **Schema validation errors after a Pydantic bump** → one or more
  rubrics drop to False. Investigate the schema change; usually
  `requirements.txt` pinning catches this before it reaches CI.

## References

- [ADR-005](../../.planning/adr/ADR-005-eval-rubric-and-budget.md) — boolean rubrics + 5pp budget
- `eval/runners/score_run.py` — gate implementation
- `agent/tests/unit/test_score_run_gate.py` — 19 unit tests on the gate
- `eval/poison/poison-extraction-impossible-001.json` — the canary case
- `scripts/run_poison_eval_case.py` — canary driver
