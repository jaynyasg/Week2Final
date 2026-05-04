# Week1

## Production deployment

The application is deployed on **Render** (primary production target). Fly.io remains running for ~72 hours as a rollback option.

| Component | Render URL |
| --- | --- |
| **OpenEMR** | https://clinical-copilot-4kwb.onrender.com |
| **Agent** | https://clinical-agent-vsn0.onrender.com |
| **Chat UI** | https://clinical-chat-ui.onrender.com |
| **Database** | `clinical-copilot-db:3306` (internal, private) |

For migration details, see [`deploy/docs/render-migration.md`](deploy/docs/render-migration.md) and [`deploy/docs/render-migration-inventory.md`](deploy/docs/render-migration-inventory.md).

## Agent tests

Primary command:

```bash
python -m pytest agent/tests deploy/tests -q
```

Lint (matches CI):

```bash
python -m ruff check agent
```

A typical local run is about **169 passed**, **15 skipped**; skips include optional live OpenEMR, `RUN_LATENCY_GATE`, and other gated tests (counts vary—run pytest to confirm). HTTP-focused coverage includes [`test_http_deps.py`](agent/tests/unit/test_http_deps.py), [`test_http_logging_observability.py`](agent/tests/integration/test_http_logging_observability.py), and [`test_openemr_base_url_misconfiguration.py`](agent/tests/integration/test_openemr_base_url_misconfiguration.py) (OpenEMR base URL wiring regressions).

CI runs **ruff** and **pytest** on `agent/tests` and `deploy/tests` on **GitLab** (`.gitlab-ci.yml`) and **GitHub Actions** (`.github/workflows/agent-tests.yml`).

Planning and contribution norms: [CONTRIBUTING.md](CONTRIBUTING.md).

### Project narrative (reviewer-friendly)

Single overview of decisions, users, eval, cost, observability: [`PROJECT-SHOWCASE.md`](PROJECT-SHOWCASE.md) (**living document**—update as milestones land).

### Gauntlet / course submission (quick links)

| Deliverable | Location |
| --- | --- |
| **Users / workflows / use cases (Stage 4, source of truth)** | [`USERS.md`](USERS.md) Part 1 ([`USER.md`](USER.md) is an alias) |
| Architecture (+ executive summary) | [`ARCHITECTURE.md`](ARCHITECTURE.md) |
| Audit | [`AUDIT.md`](AUDIT.md) · [`AUDIT_V2.md`](AUDIT_V2.md) · [`DOCUMENT-CONTROL.md`](DOCUMENT-CONTROL.md) (Word vs markdown authority) |
| AI cost analysis (vendor list prices + modeled examples) | [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md) |
| Eval snapshot / how to reproduce results | [`.planning/eval-artifacts/2026-05-01-submission-prep-snapshot.md`](.planning/eval-artifacts/2026-05-01-submission-prep-snapshot.md) |
| Observability gap inventory | [`.planning/observability-gap-analysis.md`](.planning/observability-gap-analysis.md) |

**Deployed agent (Render)** — smoke check:

```bash
curl -fsS https://clinical-agent-vsn0.onrender.com/agent/health
```

Configure OpenEMR origin per [`deploy/docs/render-migration.md`](deploy/docs/render-migration.md). **Demo (3–5 min):** show OpenEMR session → chat panel → multi-turn follow-up → point to `verified` / `verification_notes` in JSON; tie narrative to use cases in [`USERS.md`](USERS.md) Part 1 and fork vs scaffold boundaries from [`.planning/ROADMAP.md`](.planning/ROADMAP.md).

### Sample patient CSV fixtures (synthetic)

- Directory: [`fixtures/sample-patients/`](fixtures/sample-patients/) (Synthea-style exports). The **Docker / Fly agent image** copies this tree for `AGENT_LLM_CSV_TOOLS` demos (`Dockerfile.agent`).
- **One-command local agent:** `docker compose -f docker-compose.agent-demo.yml up --build` (set `OPENAI_API_KEY` for model-chosen tools). Clinician prompts: [`deploy/CLINICIAN-WORKFLOWS.md`](deploy/CLINICIAN-WORKFLOWS.md).
- Validate: `python scripts/validate_sample_patient_fixtures.py` (full FK scan, ~10s) or `--quick` for CI.
- **GitHub:** run [Validate sample patient fixtures](.github/workflows/validate-sample-fixtures.yml) manually (`workflow_dispatch`) for the full scan without waiting on PR CI.

### Documentation index

- [`CHANGELOG.md`](CHANGELOG.md) — notable repo changes (living)
- [`SECURITY.md`](SECURITY.md) — how to report vulnerabilities responsibly
- [`PROJECT-SHOWCASE.md`](PROJECT-SHOWCASE.md) — end-to-end project story + key decisions (update as work completes)
- [`USERS.md`](USERS.md) — Stage 4: primary user, workflow, use cases + why conversational agent; Part 2 = RBAC
- [`AI-COST-ANALYSIS.md`](AI-COST-ANALYSIS.md) — OpenAI / Fly / Langfuse list prices + worked examples
- [CONTRIBUTING.md](CONTRIBUTING.md)
- [.planning/ROADMAP.md](.planning/ROADMAP.md)
- [.planning/STATE.md](.planning/STATE.md)
- [.planning/REQ-TEST-TRACEABILITY.md](.planning/REQ-TEST-TRACEABILITY.md)
- [.planning/FORK-CHECKLIST.md](.planning/FORK-CHECKLIST.md)
- [MAINTAINERS.md](MAINTAINERS.md)
- [.planning/eval-artifacts/README.md](.planning/eval-artifacts/README.md)
- [deploy/docs/operator-runbook.md](deploy/docs/operator-runbook.md) (operator triage)

### Troubleshooting

| Symptom | Where to look |
| --- | --- |
| **401** / auth failures | [deploy/docs/operator-runbook.md](deploy/docs/operator-runbook.md) (structured `detail` from `/agent/chat`), [deploy/docs/render-migration.md](deploy/docs/render-migration.md#troubleshooting) |
| **502** / upstream errors | [deploy/docs/render-migration.md](deploy/docs/render-migration.md#troubleshooting) |
| **413** payload too large | [deploy/docs/operator-runbook.md](deploy/docs/operator-runbook.md) (`413 payload_too_large`) |

Local onboarding: `make doctor` (or `pwsh scripts/doctor.ps1` / `bash scripts/doctor.sh`) prints Python and pytest versions plus whether live OpenEMR E2E env flags are set.

### Optional: gated live OpenEMR E2E

These checks call the real deployed OpenEMR (and optionally your deployed agent). They are **skipped by default**. Do not commit tokens; copy variables from [`.env.example`](.env.example) into a local `.env` (gitignored).

| Variable | Purpose |
| --- | --- |
| `RUN_LIVE_OPENEMR_E2E=1` | Enable the gate (`RUN_LIVE_OPENEMR_TESTS=1` is an alias). |
| `OPENEMR_BASE_URL` | Deployed OpenEMR base URL. |
| `OPENEMR_AUTHORIZATION` | Full `Authorization` header value (e.g. `Bearer …`). |
| `OPENEMR_BEARER_TOKEN` | Raw token; tests add `Bearer` if missing. |
| `AGENT_BASE_URL` | Optional; if set, smoke `POST …/agent/chat` against a deployed agent. |

Implementation: [`agent/tests/integration/test_live_openemr_optional.py`](agent/tests/integration/test_live_openemr_optional.py) (four tests; skipped unless the env vars above are set).

## Deploy agent

### Render (production)

Full steps and context: [`deploy/docs/render-migration.md`](deploy/docs/render-migration.md). This app uses [`Dockerfile.agent`](Dockerfile.agent).

```bash
bash deploy/scripts/deploy_render.sh
```

After deploy, smoke the service:

```bash
curl -fsS https://clinical-agent-vsn0.onrender.com/agent/health
```

You can optionally run [`scripts/smoke_agent_service.sh`](scripts/smoke_agent_service.sh), or on Windows [`scripts/smoke_agent_service.ps1`](scripts/smoke_agent_service.ps1).

### Legacy: Fly.io deployment (rollback target)

Fly.io remains available for ~72 hours as a rollback target. Full steps: [`deploy/README-fly-agent.md`](deploy/README-fly-agent.md). This app uses [`fly.agent.toml`](fly.agent.toml) and [`Dockerfile.agent`](Dockerfile.agent).

For **502/500** responses or **auth** problems, see [Troubleshooting](deploy/README-fly-agent.md#troubleshooting) in that guide.

Optional `workflow_dispatch` deploy: [`.github/workflows/fly-agent-manual.yml`](.github/workflows/fly-agent-manual.yml) (repo secret `FLY_API_TOKEN`); concurrency queues overlapping runs.

```bash
fly deploy --config fly.agent.toml
fly secrets set OPENEMR_BASE_URL=https://your-openemr.example/
```

After deploy, smoke the service (replace the host with your Fly app URL):

```bash
curl -fsS https://<your-app>.fly.dev/agent/health
```

Do not put tokens or other secrets in the README; configure them via `fly secrets` or your shell environment.

## Getting started

To make it easy for you to get started with GitLab, here's a list of recommended next steps.

Already a pro? Just edit this README.md and make it your own. Want to make it easy? [Use the template at the bottom](#editing-this-readme)!

## Add your files

* [Create](https://docs.gitlab.com/user/project/repository/web_editor/#create-a-file) or [upload](https://docs.gitlab.com/user/project/repository/web_editor/#upload-a-file) files
* [Add files using the command line](https://docs.gitlab.com/topics/git/add_files/#add-files-to-a-git-repository) or push an existing Git repository with the following command:

```
cd existing_repo
git remote add origin https://labs.gauntletai.com/jaygodfrey/Week1.git
git branch -M main
git push -uf origin main
```

## Integrate with your tools

* [Set up project integrations](https://labs.gauntletai.com/jaygodfrey/Week1/-/settings/integrations)

## Collaborate with your team

* [Invite team members and collaborators](https://docs.gitlab.com/user/project/members/)
* [Create a new merge request](https://docs.gitlab.com/user/project/merge_requests/creating_merge_requests/)
* [Automatically close issues from merge requests](https://docs.gitlab.com/user/project/issues/managing_issues/#closing-issues-automatically)
* [Enable merge request approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/)
* [Set auto-merge](https://docs.gitlab.com/user/project/merge_requests/auto_merge/)

## Test and Deploy

Use the built-in continuous integration in GitLab.

* [Get started with GitLab CI/CD](https://docs.gitlab.com/ci/quick_start/)
* [Analyze your code for known vulnerabilities with Static Application Security Testing (SAST)](https://docs.gitlab.com/user/application_security/sast/)
* [Deploy to Kubernetes, Amazon EC2, or Amazon ECS using Auto Deploy](https://docs.gitlab.com/topics/autodevops/requirements/)
* [Use pull-based deployments for improved Kubernetes management](https://docs.gitlab.com/user/clusters/agent/)
* [Set up protected environments](https://docs.gitlab.com/ci/environments/protected_environments/)

***

# Editing this README

When you're ready to make this README your own, just edit this file and use the handy template below (or feel free to structure it however you want - this is just a starting point!). Thanks to [makeareadme.com](https://www.makeareadme.com/) for this template.

## Suggestions for a good README

Every project is different, so consider which of these sections apply to yours. The sections used in the template are suggestions for most open source projects. Also keep in mind that while a README can be too long and detailed, too long is better than too short. If you think your README is too long, consider utilizing another form of documentation rather than cutting out information.

## Name
Choose a self-explaining name for your project.

## Description
Let people know what your project can do specifically. Provide context and add a link to any reference visitors might be unfamiliar with. A list of Features or a Background subsection can also be added here. If there are alternatives to your project, this is a good place to list differentiating factors.

## Badges
On some READMEs, you may see small images that convey metadata, such as whether or not all the tests are passing for the project. You can use Shields to add some to your README. Many services also have instructions for adding a badge.

## Visuals
Depending on what you are making, it can be a good idea to include screenshots or even a video (you'll frequently see GIFs rather than actual videos). Tools like ttygif can help, but check out Asciinema for a more sophisticated method.

## Installation
Within a particular ecosystem, there may be a common way of installing things, such as using Yarn, NuGet, or Homebrew. However, consider the possibility that whoever is reading your README is a novice and would like more guidance. Listing specific steps helps remove ambiguity and gets people to using your project as quickly as possible. If it only runs in a specific context like a particular programming language version or operating system or has dependencies that have to be installed manually, also add a Requirements subsection.

## Usage
Use examples liberally, and show the expected output if you can. It's helpful to have inline the smallest example of usage that you can demonstrate, while providing links to more sophisticated examples if they are too long to reasonably include in the README.

## Support
Tell people where they can go to for help. It can be any combination of an issue tracker, a chat room, an email address, etc.

## Roadmap
If you have ideas for releases in the future, it is a good idea to list them in the README.

## Contributing
State if you are open to contributions and what your requirements are for accepting them.

For people who want to make changes to your project, it's helpful to have some documentation on how to get started. Perhaps there is a script that they should run or some environment variables that they need to set. Make these steps explicit. These instructions could also be useful to your future self.

You can also document commands to lint the code or run tests. These steps help to ensure high code quality and reduce the likelihood that the changes inadvertently break something. Having instructions for running tests is especially helpful if it requires external setup, such as starting a Selenium server for testing in a browser.

## Authors and acknowledgment
Show your appreciation to those who have contributed to the project.

## License
For open source projects, say how it is licensed.

## Project status
If you have run out of energy or time for your project, put a note at the top of the README saying that development has slowed down or stopped completely. Someone may choose to fork your project or volunteer to step in as a maintainer or owner, allowing your project to keep going. You can also make an explicit request for maintainers.
