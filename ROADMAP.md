# Holly roadmap

Handoff from the planning session. Phase 1 is done on branch `pwa-dashboard`; continue from phase 2.

## Current state
Static nginx dashboard (`dashboard/`, now an installable PWA), hardened `compose.yaml`
(127.0.0.1:8080), CI in `.github/workflows/ci.yml` (validate on push/PR; manual,
default-branch-only Tailscale+SSH deploy of one allowlisted app). No agents, queue,
notifier or DB yet. Dev uses `-p holly-dev` on port 8081 (see README).

## Decisions
- Interfaces: PWA dashboard (HTTPS via `tailscale serve`) plus a Telegram bot (long polling, allowlisted user IDs). No native Swift app, no WhatsApp.
- Python services use uv (`pyproject.toml` + `uv.lock`, `uv sync --locked`).
- One compose service and same-named directory per app. Add each to the workflow `options` and the deploy `case` allowlist.
- Single production environment; local dev with `-p holly-dev`. Merges do not auto-deploy: deploy by manual dispatch on the default branch.
- Secrets: AWS Secrets Manager (or SSM SecureString). Never in the repo or images. The loft host authenticates with IAM Roles Anywhere (short-lived credentials), one least-privilege role per app. Dev uses separate secrets.
- AWS compute is optional and on demand (Lambda/Fargate/EC2 spot for heavy embedding or LLM jobs, triggered by the task runner). The loft stays the always-on home. Provision with IaC in `infrastructure/`, GitHub OIDC for CI roles, budgets and billing alarms.

## Phases
1. [x] Dashboard PWA: manifest, icons, service worker, CI checks.
2. [ ] Core `api` service (FastAPI + uv): DB on a named volume, agent registry, health/status endpoints; dashboard consumes it.
2b. [ ] AWS foundation: IaC for Secrets Manager, IAM Roles Anywhere + per-app roles, KMS, budget alarms; shared cached secrets helper (never log secrets).
3. [ ] `notifier` service: Telegram + web push; agents post events to it internally.
4. [ ] Task runner: durable queue, checkpointing, retries, cancellation, spend limits, resource limits.
4b. [ ] Optional AWS burst compute, with cost caps.
5. [ ] Appliance-docs RAG agent: ingest PDFs from a volume, embeddings + vector store, Q&A via Telegram and dashboard.
6. [ ] Email triage: read-only access, schools first, daily digest; decide hosted vs local LLM.
7. [ ] Vinted order tracker: parse order emails, dashboard status, alerts.
8. [ ] CI per app: extend allowlists, pytest via uv in `validate`, Dependabot, optional OIDC infra-deploy workflow.

Each phase is its own PR and deploys per app.

## Risks
Email data sensitivity; deploy user in the docker group is effectively root; LLM costs; redeploying an agent can interrupt its work; loft offline from AWS (cache secrets with a short TTL).
