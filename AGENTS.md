# AGENTS.md

A short guide for coding agents and new developers. Deeper detail is in the docs listed at the end.

## What this repo is

- The Federated Node (FN): a Kubernetes-deployed service that runs analysis tasks against local datasets and delivers the results back through git.
- `nexus-api` (FastAPI) owns the record and the rules: projects, datasets, repositories, secrets, triggers, tasks, results. Keycloak handles users and tokens. `nexus-ui` is a React admin UI for it.
- Node config (providers, secrets, repositories, datasets, projects) is Kubernetes custom resources; the nexus operator (Kopf) syncs them into nexus-api (ADR 0032). In dev they are the files in `config/`, applied with `kubectl apply -f`.
- Dagster pipelines ingest merged pull requests from GitHub or Gitea, launch a task per pull request, and deliver results as a pushed branch plus a results pull request.
- Shipped as one Helm chart (`k8s/federated-node`) with Traefik (Gateway API), Keycloak, Postgres, and optional Dagster and Gitea (both `enabled: false` by default).

## Repo map

- `nexus/api/` - the backend (FastAPI, SQLAlchemy, Alembic).
  - `app/__init__.py` builds the app. Routers (endpoints only), grouped by URL scope: `app/routers/globals/*_api.py` (`/global/...`),
    `app/routers/projects/*_api.py` (`/projects/...`); `app/routers/auth_api.py` (login, token refresh, password reset),
    `app/routers/healthcheck_api.py` (probes and the health roll-ups). Node settings (`/global/settings`, any JSON value by name) are `app/routers/globals/settings_api.py`; nexus-api never calls Dagster.
  - `app/health/` - the health checks the healthcheck routes call; `app/helpers/secret_store.py` - picks the secret store (the Kubernetes one is in `fednode/clients/kubernetes/secret_store.py`).
  - `app/dtos/` - Pydantic response DTOs (ADR 0016); `app/models/` - SQLAlchemy models.
  - `app/clients/` - the clients nexus-api builds once and shares (`keycloak.py`: the service account's session and `get_keycloak()`; `dagster.py`; `kubernetes.py`: `get_kubernetes()`, built on first use). The clients themselves, and the Keycloak rules, login and admin calls, are in `fednode.clients.*` (ADR 0039); git sessions per repository are `repository_session` in `app/helpers/git.py`.
  - Pull request storage and fan-out (`PullRequest.store`, `TriggerRepository.ingest`, `ProjectTriggerRepository.create_triggers`), the results directory check (`Project.check_results_dir_not_watched`) and the token checks (`GitRepositoryMixin.require_token_allowed`) are methods of `app/models/`. A task's pinned configuration and launch rules are methods of `app/models/task.py`; a run's Secret and ConfigMap are `app/helpers/run_resources.py`; the task compute checks are `TaskCompute` in `fednode`.
  - `app/rules/` - state rules, ownership, authorization. `app/database/` - the model base, queries, soft delete.
  - `app/helpers/` - errors, request wrappers, git tokens and directory paths (`git.py`) and the env-derived constants and task spec limits in `const.py`.
  - `migrations/versions/` - a single baseline migration (`001_baseline.py`, see ADR 0023).
  - `tests/` - unit tests; `integration_tests/` - Keycloak integration scripts.
- `nexus/ui/` - React + Vite + TypeScript admin UI; API client and generated types in `src/api/`.
- `engine/` - the Dagster code: `codelocs/<name>/` is one code location each (`codelocs/core` is the node's pipelines), `lib/` the helpers they share, `tests/` the tests.
  - `definitions/sensors/git/` - pull request ingest and evaluate sensors and jobs.
  - `definitions/sensors/task/` - launcher, run status, reconcile, delivery, results PR sync.
  - `definitions/sensors/settings_sync.py` - always on; starts and stops the other sensors from the node settings `sensor.<name>`.
  - `definitions/` - `jobs.py`, `ops.py`, `pipes.py`, `resources.py`, `run_config.py`.
  - `delivery/` - results packaging and git push. The git provider clients are in `fednode/clients/git/`.
  - `definitions/backend.py` - builds the nexus-api client (`BackendSession`, password read at every login); `models/` - Dagster-side models of API responses.
- `nexus/operator/` - the Kopf operator: `nexus_operator/sync.py` (one sync and delete per kind), `main.py` (handlers); CRDs in `k8s/federated-node/crds/`.
- `config/` - dev node config as custom resources (`kubectl apply -f config/`; `fncli gitea setup -f` makes their Gitea repos and Secrets first).
- `fednode/` - the shared package (ADR 0039), installed by nexus-api, Dagster and fncli: the clients, transport and settings. Import name `fednode.*`.
  - `http.py`: `RetryAdapter` is transport only (timeouts, 429 retry). `BaseSession` holds the access token (a `TokenStore` from `tokens.py`: memory, or a Kubernetes Secret), signs in with the subclass's `login()`, and signs in again once on a 401. `KeycloakSession`, `BackendSession` and the git clients are sessions; a service builds one per account or repository and keeps it.
- `fednode/cli/` - `fncli`, the dev/ops CLI (ADR 0018); commands in `cmds/`, e2e suites in `tests/e2e/`.
- `k8s/federated-node/` - the Helm chart: `templates/`, `values.yaml`, `values.schema.json`, `dev.example.values.yml`, helm-unittest suites in `tests/`.
- `build/` - images for Keycloak, `kc-init`, an Alpine helper, and the helm-unittest runner.
- `projects/` - the real projects (each with a seeded database and a task image) and their chart, driven by `fncli project` (see `projects/README.md`); `demo` is the small task image (`demo-fn`) fncli and the e2e suites use.
- `scripts/` - cluster, deploy, build, lint, pip-compile and test helpers (wrapped by the mise tasks in `mise.toml`).
- `Tiltfile`, `tilt/`, `.tilt/` - the Tilt dev loop (ADR 0020); `docker-bake.hcl` - image build targets.
- `project/decisions/` - ADRs; `docs/` - architecture docs (`docs/architecture/`) and JSON schemas (`docs/schemas/`).

## Dev loop

Run from the repo root. `mise tasks` lists the tasks. First-time setup: `mise run configure` creates `.dev.env` and `dev.values.yaml` from the examples; the first Keycloak user defaults to `admin@fn.local` / `admin` (`--proxy` / `--ca-cert` set up a TLS-intercepting proxy or a private CA, `--no-proxy` / `--no-ca` remove it, see the wiki's `Behind-A-Proxy`); the rest is in the wiki's `Run-Locally` (and `Flux-Dev-Loop` for a local Flux install).
Run `mise run setup` once per checkout (installs the pinned tools and the per-package venvs), and `mise trust` if mise asks. `mise run doctor` re-checks mise, the venvs (`pip check`) and where `fncli` resolves; `setup` ends with it.

1. Cluster (human developers only): `mise run cluster up` / `mise run cluster down` (`scripts/cluster.sh`) create or delete the kind cluster `fn` and the local registry at `localhost:5001`. Agents never run these; they work against a cluster that already exists. Run `mise run helm deps` once first (`charts/` is gitignored).
2. Release:
   - `mise run deploy` - build all images and `helm upgrade --install` with dev values, then restart the app pods. Safe to rerun, so it is also how chart changes go out (claims the cluster for this worktree).
   - `mise run teardown` - remove the release and its data, keep the cluster. To start clean, `mise run teardown` then `mise run deploy`.
   - `mise run reload-app` - rebuild only the Dagster and nexus-api images and restart their pods.
   - `mise run deploy-owner` - which worktree owns the cluster; `mise run show-db-passwords` - generated DB passwords.
3. Tilt: `tilt up` and `tilt down` (no mise task). `mise run portfwd` port-forwards the services when Tilt is not running.
   - Live reload: edits in `nexus/api/app/` and `engine/` are synced and the process restarts.
   - Rebuild: `requirements.txt`, `alembic.ini` and migrations rebuild the image; chart changes need `mise run deploy`.
   - Port-forwards: nexus-api `localhost:5000` (docs at `/docs`), nexus-ui `8088`, Dagster UI `3000`, Gitea `4000`, Keycloak `8080`, Postgres `5432`, Tilt dashboard `10350`.
   - Wait for readiness: `tilt wait --for=condition=Ready uiresource/nexus-api --timeout=180s`.
4. Typical loop: edit code -> Tilt reloads the pod -> run the unit tests for what you changed -> widen to the package suite.

### Worktrees and cluster ownership

- Work in a git worktree per branch: `mise run worktree --name <dir> --branch <branch> [--base <ref>]` creates a sibling worktree and copies in the gitignored dev config (`.dev.env`, `dev.values.yaml`).
- One worktree owns the shared dev cluster at a time (`scripts/deploy_owner.sh claim|check|show|release`). `mise run deploy` claims it and refuses if another worktree owns it.
- Before deploy or teardown, check `mise run deploy-owner`. Never take over another worktree's cluster (`mise run deploy --force-owner`) without asking.
- A dev container (`.devcontainer/`) can be used instead of local tools; it shares the host's Docker, kind cluster and network, so the ownership rules above apply inside it too. It mounts the checkout's parent folder at its host path, so git and the cluster owner work there only for the main repo and worktrees beside it (`mise run worktree`).
- Clean up behind you: remove a worktree you made for temporary work as soon as it is no longer needed, and remove a branch's worktree once the branch is merged or its PR closed (`git worktree remove <dir>`, then `git worktree prune`). Only remove worktrees with no uncommitted changes; release the cluster first if the worktree owns it.

Testing rule: first run only the unit tests for the files or package you changed. Widen to the full package suite only when those pass or the change is cross-cutting. Do not run the e2e suites unless explicitly asked: they need a deployed cluster and take a long time.

## Commands

Images:

- `mise run build` - build every dev image with `docker buildx bake` (`scripts/build_images.sh`), tagged `latest`, and package the chart as `0.0.0-dev.<UTC timestamp>`; both pushed to `localhost:5001`, the chart version recorded as `FN_CHART_VERSION` in `.generated.env` (`scripts/build.sh`).
- `mise run image --target nexus-api-fn` - one bake target. To pick it up, restart just that deployment, or use Tilt live reload or `mise run reload-app` (nexus-api and Dagster).
- The `images-release` task (`--tag x.y.z`) builds the release images locally.

Dependencies (Python):

- Declare in the component's `pyproject.toml`, then `mise run pip-compile --dir <dir>` (e.g. `mise run pip-compile --dir nexus/api`). This runs `scripts/pip_compile.sh`, which writes a hashed, pinned `requirements.txt`. Commit both.
- `mise run pip-compile --dir nexus/api --out requirements-dev.txt` writes the dev requirements; extra flags after `--` (for example `-- --upgrade`) go to pip-compile.

Tests and lint:

- nexus-api: `cd nexus/api && ./run_tests.sh local tests/test_projects_api.py` (docker compose with Postgres; second argument is the pytest path). Faster venv runs: `nexus/api/run_local_tests.sh` (setup in its header).
- Dagster app and fncli: `cd engine && ./run_tests.sh local fncli/tests/test_cli.py` (docker compose; pytest `testpaths` are `app/tests` and `fncli/tests`). `mise run tests-dagster` runs all in CI mode.
- Operator: `./nexus/operator/run_tests.sh [tests/test_sync.py]` (`mise run tests-operator`).
- UI: `cd nexus/ui && npm ci && npm test` (vitest); `npm run typecheck` for types.
- Chart: `mise run helm lint`, `mise run helm template` (no cluster needed), `mise run helm tests` (helm-unittest).
- Lint: `mise run pylint` (nexus-api), `mise run pylint dagster`, `mise run pylint operator`, `mise run hadolint` (Dockerfiles).
- End-to-end: `pytest dagster --e2e [success|failure|failure_long] -v` from the repo root. Needs a running dev cluster deployed from the branch under test, and `.dev.env`; see `fednode/tests/e2e/README.md`. Without `--e2e` these tests are skipped.

## Conventions

- ADRs live in `project/decisions/` as `NNNN-short-title.md`, MADR style (Context, Decision, Consequences, Alternatives considered, Open questions), present tense. Add each new one to the index tables in `project/decisions/README.md` and `docs/README.md`.
- PR titles follow Conventional Commits: `type(scope): description`, e.g. `feat(tasks): default-deny task network egress`.
- PRs use `.github/PULL_REQUEST_TEMPLATE/pull_request_template.md` (summary, tests, `CHANGELOG.md`).
- Python imports go at the top of the module.
- pylint config: `nexus/api/pylintrc`, `engine/pylintrc`; `max-line-length=120`.
- Python dependencies are pinned with hashes in `requirements.txt`; use `~=` specifiers in `pyproject.toml`.
- Secrets are Kubernetes Secrets referenced by name from values (e.g. `firstUserSecret`); secret values never go in values files, examples or committed `.env` files. `.dev.env` and `dev.values.yaml` are gitignored.
- Generated, machine-local files (env, values, fncli contexts, test CAs) live in the repo and are gitignored, in the standard place for their kind (`.generated.env`, `k8s/federated-node/generated.values.yaml`, `bootstrap/`), never under `~/`. The one exception is `~/.fn/data`, the cluster's volume data shared by every worktree.
- API responses are built through DTOs; state changes go through the transition tables in `nexus/api/app/rules/state_rules.py` (ADR 0005, a refused move is a 409).
- nexus-api decides, Dagster carries out decisions (ADR 0021); Dagster and fncli parse API responses into their own models.
- CI (`.github/workflows/build.yml`) selects checks by changed area, keeps a required `ci-ok` check for pull requests and merge queues, and publishes docs previews through `.github/workflows/docs.yml`.

## Working tips for agents

- Find code with `git grep -n <symbol>` and read the lines around the hits; avoid reading whole modules.
- Start from the router (`nexus/api/app/routers/globals/<resource>_api.py` or `app/routers/projects/<resource>_api.py`), DTO, model, then helper; on the Dagster side, from the sensor in `engine/codelocs/core/sensors/`.
- Follow the testing rule above; pass the test path to `run_tests.sh`.
- Generated files, and how to regenerate them:
  - `requirements.txt` / `requirements-dev.txt` - `mise run pip-compile --dir <dir>`.
  - `nexus/api/openapi.json` - `cd nexus/api && python dump_openapi.py` (needs the API's dependencies).
  - `nexus/ui/src/api/schema.d.ts` - `cd nexus/ui && npm run gen:api` (from `openapi.json`).
  - Migrations: see `nexus/api/migrations/README` and ADR 0023 before adding one.
- Chart changes: keep `values.yaml` and `values.schema.json` in step, and add or update a suite in `k8s/federated-node/tests/`.

- Keycloak handles users and tokens; see [Authentication](docs/versions/2.x/docs/Authentication.md) for OIDC claims, node roles and system accounts.
- The shared FedNode settings and CLI package are documented in [FedNode tooling](docs/versions/2.x/docs/FedNode.md).
- `nexus/api/app/` is organised by URL scope and owning area; see the repo map above before adding a route or helper.

## Read next

- The wiki's `Run-Locally` and `Flux-With-Local-Gitea` - the local dev cluster; `Deploy-Core` - production deploy; `Set-Up-A-Project` and `Using-fncli` - setting up projects, and `fncli`.
- `docs/versions/2.x/docs/` - the 2.x user and operator docs (published to the docs site with MkDocs): `Deploy-Core` plus one deploy page per platform, `Prerequisites`, `Datasets`, `Researcher-Guide`, `Operations`, `Architecture`, `Using-The-API`. The GitHub wiki is the frozen 1.x docs; nothing syncs to it.
- `docs/README.md` - reviewer's guide: every ADR, the docs by topic, a reading order.
- `docs/architecture/entities.md`, `flows.md`, `revoke-and-enabled.md`, `sensors/` - schema, states, flows, one doc per sensor.
- `project/decisions/README.md` - ADR index; `project/TESTING.md` - testing notes.
- `fednode/cli/README.md`, `k8s/federated-node/README.md`, `SETUP_GIT_APPS.md` (now a pointer to the wiki).
