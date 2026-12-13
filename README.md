# holly
A self-hosted family dashboard and household command centre with an IQ of 6,000 (the same IQ as 6,000 PE teachers).

Holly currently provides a small dashboard and a deployment foundation, not an
LLM, agent scheduler, task queue, or live app-status monitor. Add links to
`dashboard/index.html` as household apps become available. Safari on iPhone,
iPad and Mac can open the dashboard and add it to the Home Screen. It is an
installable PWA (manifest, icons and an offline-fallback service worker); it
needs HTTPS, which `tailscale serve` provides. Push notifications will arrive
with the notifier service.

## Host and private access

1. Install Docker Engine, the Docker Compose plugin, and Tailscale on the Linux
   host. Keep them patched. Sign the host into your tailnet.
2. The dashboard binds only to `127.0.0.1:8080`. Enable HTTPS and MagicDNS for
   your tailnet, then run `tailscale serve --bg http://127.0.0.1:8080` on the
   host. Open the HTTPS address reported by `tailscale serve status` on Apple
   devices signed into the tailnet. Do not use Tailscale Funnel or forward the
   dashboard port to the internet.
3. Use tailnet policy to allow only household users to reach the host's HTTPS
   port. Restrict SSH to the deployment identity described below, and use the
   host firewall to block SSH from other networks. Disable password SSH login
   after confirming key-based access works. Tailnet access is the dashboard's
   access control; it has no separate login. Avoid placing sensitive data on
   it unless all permitted tailnet users should see it.

## CI and deployment

Pushes and pull requests build and smoke-test the dashboard and core API, and run the API pytest suite. To deploy, merge
to the default branch and run **CI and deployment** using **Run workflow**,
choosing the app. Only the default branch can deploy, validation must pass, and
production deployments are serialized. Deploying a service uses Compose
`--no-deps`, so it does not restart other services. `dashboard`, `api`, and `rag` are
the current deployable apps.

Before the first deployment:

1. Create a GitHub `production` environment, restrict it to the default branch
   and require reviewers. Protect the default branch and workflow changes.
2. Configure a Tailscale workload identity federation credential for this
   repository's `production` environment, with `auth_keys` write scope and
   `tag:holly-ci`. Restrict this tag in tailnet policy to SSH (port 22) on the
   host only. Follow Tailscale's GitHub Actions workload identity instructions;
   constrain the identity to this repository and environment.
3. Create a dedicated host deployment user with SSH key authentication and
   access to Docker. Use the `restrict` option on its `authorized_keys` entry
   to disable forwarding and PTY access while allowing remote commands.
   Docker access is effectively root access: only trusted maintainers may deploy
   or change the workflow, and the host must not run untrusted workloads. The
   deployment user needs a writable home directory; deployments use `~/holly`.
4. Add these **environment secrets** to `production`:
   - `TS_OAUTH_CLIENT_ID` and `TS_AUDIENCE`: the workload identity client ID
     and audience.
   - `DEPLOY_HOST`: the host's Tailscale IP or MagicDNS name.
   - `DEPLOY_USER`: the dedicated SSH username.
   - `SSH_PRIVATE_KEY`: its dedicated Ed25519 private key.
   - `SSH_KNOWN_HOSTS`: the host's verified SSH host-key entry for
     `DEPLOY_HOST`. Verify the fingerprint through a trusted channel, not
     blindly with `ssh-keyscan`.

The workflow connects as an ephemeral tailnet node and verifies the SSH host
key. Never put credentials or household data in the repository or container
images. Review and update the pinned Actions and base image regularly. If a
deployment fails, existing unrelated services keep running; revert the faulty
change on the default branch and redeploy the affected app.

## Core API

The `api` service has no public host port; the dashboard proxies `/api/` to it
over the private Compose network. Its SQLite database is stored at
`/data/holly.db` in the project-scoped `api-data` volume. Back up this volume
before upgrades or destructive maintenance. Do not use `docker compose down -v`
in production because that removes API data.

Run the API tests and development stack from the repository root:

```sh
cd api
uv sync --locked
uv run pytest -q
cd ..
HOLLY_BIND_PORT=8081 docker compose -p holly-dev up -d --build
curl http://127.0.0.1:8081/api/health
```

The API exposes `/health`, `/status`, `/agents`, and mutation routes under
`/agents/{id}`. The dashboard presents agent status through these same-origin
`/api/` routes. The API registry has no authentication of its own, so keep host
ports and tailnet access restricted.

## Development and future workloads

Work in a separate checkout, not the deployment user's `~/holly` directory.
Use a different Compose project and port so development does not replace
production containers, networks or project-scoped volumes:

```sh
HOLLY_BIND_PORT=8081 docker compose -p holly-dev up -d --build
curl http://127.0.0.1:8081/
HOLLY_BIND_PORT=8081 docker compose -p holly-dev down
```

Port 8081 is local to the Linux host. To access it remotely, use an SSH tunnel
over the tailnet rather than publishing it publicly. Avoid `down -v` on
production: it removes project volumes.

Use [uv](https://docs.astral.sh/uv/) for Python app and agent dependencies.
For a new Python service, initialize its project with `uv init`, add dependencies
with `uv add`, and commit its `pyproject.toml` and `uv.lock`. Use
`uv sync --locked` in development and builds so they use the committed lockfile.
The dashboard is static and is proxied together with the FastAPI core API. The API uses uv and SQLite persisted in the project-scoped `api-data` volume. The appliance RAG service uses uv, FastAPI and Chroma persisted in the project-scoped `rag-data` volume. Its dashboard routes are `/rag/`; ingest public PDF URLs through `POST /rag/ingest` and chat through `POST /rag/chat`. Configure Bedrock credentials separately and set the configured region/project data-retention mode to `none` before production use.

To migrate RAG Chroma data to the production host, first stop the dev RAG service, export with `python rag/scripts/migrate_chroma.py export <dev-data> <archive.tar.gz>`, verify the `.sha256` sidecar, transfer both by SSH/Tailscale, and import with `python rag/scripts/migrate_chroma.py import <archive.tar.gz> <production-data>`. Quiesce writes during export and keep the existing production data backup until the `/rag/health` and retrieval smoke test pass.

For each new app, add a separate Compose service and a same-named build context
directory, add its service name to both the workflow choice and deploy
allowlist, and link it from the dashboard. Limit CPU and memory so development
and agent jobs cannot monopolize the host. Store persistent state outside containers, back it up,
and keep development data and API credentials separate from production.
Long-running agents need their own durable queue/checkpointing, cancellation,
retries, monitoring and provider spending limits before production use.
Deploying the agent service itself can interrupt its work; Compose alone does
not guarantee task recovery or schedule LLM jobs.
