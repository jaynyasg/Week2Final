# clinical-chat-ui

> **Legacy — Fly.io deployment.** As of 2026-05, the production stack runs on Render. This document remains as a rollback reference during the migration grace period (~72h). For current deployment and operations, see [`render-migration.md`](../deploy/docs/render-migration.md) and [`render.yaml`](../render.yaml).

React + Vite UI for the clinical agent chat.

Build: `npm install && npm run build`. Dev: `npm run dev`. Preview: `npm run preview`.

Environment variables are documented in `../.env.example`; use `VITE_AGENT_BASE_URL` and optional `VITE_EMBEDDED` in a `.env` file next to this package.
