# ADR-001: Migrate the Clinical Co-Pilot stack from Fly.io to Render

**Status:** Accepted (executed 2026-05-04)
**Date:** 2026-05-04
**Deciders:** Jay Godfrey (project owner)
**Supersedes:** Original Fly.io ADR in `deploy/docs/deployment.md`

## Context

The Week 1 stack ran on Fly.io: OpenEMR, MariaDB, FastAPI agent, and a standalone chat-ui — four apps in `iad`, MariaDB private over Fly's 6PN, OpenEMR + agent + chat-ui public over `*.fly.dev`. That topology met every Week 1 requirement: ~$13/mo, smoke tests green, private DB.

Mid-Week-2 sprint, the project owner asked to "switch from Fly.io to Render." Reasons cited: a different operational profile (Render-native infrastructure, dashboard, Blueprint-driven deploys) and broader future flexibility. Cost was acceptable on either platform; the migration was preference-driven, not necessity-driven.

The constraint that mattered most: **minimum margin of error.** The migration had to happen during the same week as MVP development, so operational risk had to stay low.

## Decision

Migrate all four services to Render in `virginia` region using a `render.yaml` Blueprint. Use a **fresh re-seed from Synthea** instead of carrying patient data across — this turns the highest-risk migration step (cross-platform DB transfer) into a no-op. Keep Fly running as a **rollback target for ~72 hours** before decommissioning.

## Options Considered

### Option A: Stay on Fly, defer migration to Week 3+

| Dimension | Assessment |
|-----------|------------|
| Complexity | Zero |
| Sprint-time cost | Zero |
| Aligns with stated goal | No |
| Future-flexibility cost | Pushes the same effort into a future sprint |

**Pros:** No risk to Week 2 MVP timeline. Cost stays ~$13/mo.
**Cons:** Delays the stated goal. Each future sprint that touches the platform pays a small "still on Fly" tax.

### Option B: Migrate now with data re-seed (chosen)

| Dimension | Assessment |
|-----------|------------|
| Complexity | Medium — 4 services, but no data migration |
| Sprint-time cost | ~1 working day actual; pushed MVP gate from Tue → Wed |
| Cost | Up from ~$13/mo to ~$47.50/mo |
| Risk surface | Low — Render Private Service mirrors Fly's "DB private" property; smoke tests transfer unchanged |

**Pros:** Achieves the stated goal inside the same sprint. No data-transfer risk because demo data only. Re-seed is reproducible.
**Cons:** ~3.6× cost. MVP gate slips by one day.

### Option C: Migrate now with data export/import (rejected)

**Pros:** Preserves any local state on Fly's volumes.
**Cons:** OpenEMR's MariaDB schema + uploaded documents would need a `mysqldump` + restore path between platforms. Adds the highest-risk single step in a multi-step migration. Inconsistent with the demo-data-only Week 1 ADR.

## Trade-off Analysis

The decisive trade-off was migration risk vs sprint timeline. Option B trades one MVP day for a clean, reproducible re-seed pipeline. Option C might preserve a few seeded patients but introduces a cross-platform DB transfer that could fail in twenty different ways at deploy time. Given the "minimum margin of error" mandate, accepting the one-day MVP slip in exchange for a no-data-migration cutover was the conservative choice — and it's what we executed.

Cost was a secondary trade-off. Render's published pricing is meaningfully higher than Fly's (Standard Web Service alone is $25/mo vs Fly's ~$5/mo for shared-cpu-1x). At grading scale this is irrelevant; at production scale it would warrant a re-evaluation.

## Consequences

**Easier:**
- Single source of truth for deploy: one `render.yaml`, applied via Blueprint.
- Internal service-to-service via `clinical-copilot-db:3306` (Render's workspace DNS), no `.internal` 6PN gymnastics.
- Render auto-deploys from `main` on git push — no `fly deploy` step in normal flow.
- Disk-attached web services automatically run as single instance — OpenEMR's PHP file-session requirement is enforced by the platform, not by `--ha=false` discipline.

**Harder:**
- Cohere/Render service URLs got suffixed (`clinical-copilot-4kwb.onrender.com`, `clinical-agent-vsn0.onrender.com`) when the canonical names were taken globally. Hardcoded in `render.yaml` env vars; needs dashboard-side override if names change.
- ~3.6× monthly cost. Acceptable for grading; document it in the Sunday cost report.
- MariaDB has no managed Render product, so we run it ourselves as a Private Service. Means OpenEMR upgrades and patches stay our responsibility (same as on Fly, but worth noting).

**To revisit:**
- Whether Render private services scale fine with multiple agent instances later — disk-attached services don't.
- Cost optimization (smaller plans, scheduled scaling) once we have real traffic numbers.

## Action Items

- [x] Snapshot Fly volumes pre-cutover (`vs_x9B2Z3M1...` and `vs_woPbXy0...`) — 2026-05-04.
- [x] Deploy 4-service Render Blueprint, set `sync: false` secrets, validate 8/8 smoke tests pass.
- [x] Synthea seed: 117 patients, 5860 prescriptions, 4828 vitals, 1750 labs.
- [x] Update primary docs (`README.md`, `deploy/docs/deployment.md`, `.env.example`) with Render-first orientation; demote Fly to "Legacy: rollback target."
- [ ] Phase 6 grace period (72h) — ends 2026-05-07.
- [ ] Phase 7 decommission: `fly apps destroy` × 4 after grace period + explicit user go-ahead.
- [ ] Update Sunday cost report to reflect new $/mo.

## References

- `deploy/docs/render-migration.md` — full 8-phase runbook with go/no-go gates
- `deploy/docs/render-migration-inventory.md` — Fly→Render service mapping
- `deploy/docs/deployment.md` §"Migration to Render (2026-05)" — top-of-doc summary
- `render.yaml` — canonical Blueprint
