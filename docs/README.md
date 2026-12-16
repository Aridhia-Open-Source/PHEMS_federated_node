# Contents guide for reviewing the decisions and docs

Start here. It lists every decision record (ADR) with what to check, the other docs by topic, and a reading order. Terms: a **GlobalResource** is a `Dataset`, `TriggerRepository`, `ResultsRepository` or `GitProvider` (a `Secret` is only used by GlobalResources). A **ProjectResource** is a project's own row for one: `ProjectDataset`, `ProjectTriggerRepository`, `ProjectResultsRepository`.

## Decision records

Each is in [project/decisions](../project/decisions/README.md). Add a row here when a record is added.

| No. | Title | Check |
|---|---|---|
| [0001](../project/decisions/0001-polymorphic-triggers.md) | Polymorphic Trigger (pull request or API request) | `state` sits on the parent; one task per trigger. |
| [0002](../project/decisions/0002-task-spec-and-derivation.md) | TaskSpec, and a Task derived from spec and trigger | Bad specs are a 400 or a kept REJECTED trigger, never a 500. |
| [0003](../project/decisions/0003-task-status-written-by-run-status-sensors.md) | Task status written by the run-status and reconcile sensors | Delivery never writes the status; the launcher writes FAILED only for a rule. |
| [0004](../project/decisions/0004-polymorphic-result-and-forward-only-state.md) | Polymorphic Result, forward-only step, separate state | A step only moves forward; MERGED, CLOSED, REVOKED and STALE are final. |
| [0005](../project/decisions/0005-state-transition-tables.md) | State transition tables | `TRIGGER_MOVES`, `TASK_MOVES`, `RESULT_ORDER`; 409 on a refused move. |
| [0006](../project/decisions/0006-global-resources-and-project-resources.md) | Global resources and project resources | The tables and project resources, the URL layout, datasets and the default dataset, cross-project loops. |
| [0007](../project/decisions/0007-secrets-and-secret-providers.md) | Generic Secret model and SecretProvider | A secret is a reference; the Secret rules are in [revoke-and-enabled.md](architecture/revoke-and-enabled.md#secrets). |
| [0008](../project/decisions/0008-enabled-revoked-and-soft-delete.md) | Enabled, revoked and soft delete | The two flags, what each state does, soft delete, the listed gaps. |
| [0009](../project/decisions/0009-task-pinned-to-its-configuration.md) | A task is pinned to its configuration | What the snapshot holds, the checks before launch and publish. |
| [0010](../project/decisions/0010-git-api-protocol-and-factory.md) | GitAPI protocol and factory over Gitea and GitHub | Both providers give the same results and map errors the same way. |
| [0011](../project/decisions/0011-pull-requests-stored-once-fan-out-and-cursors.md) | Pull requests stored once, fan-out, cursors | Match rule, the two cursors, `skip_gap`, backfill only at project enable. |
| [0012](../project/decisions/0012-github-ingest-pulls-endpoint.md) | Ingest merged pull requests through the pulls endpoint | Cursor handling, paging, truncated file lists. |
| [0013](../project/decisions/0013-results-delivered-as-branch-and-pull-request.md) | Results delivered as a pushed branch plus a pull request | Layout under `target_dir`, size cap, resume after a partial push. |
| [0014](../project/decisions/0014-dagster-pipeline-ops-sensors-and-retries.md) | Dagster pipeline: ingest op, twelve sensors | Batches of 100, one interval, run from chart defaults (a node setting overrides one), 409 as skip. |
| [0015](../project/decisions/0015-run-keys-retries-and-results-pr-sync.md) | Run keys, retries and the results pull request sync | Run keys and retries; delivery retry; the sync reconciler's limits. |
| [0016](../project/decisions/0016-pydantic-dto-layer.md) | Pydantic DTO layer for API responses | Responses go through DTOs; request validation gives a 422. |
| [0017](../project/decisions/0017-authorization-detached-from-dar-and-keycloak.md) | Authorization detached from DAR, Keycloak and whitelisted images | What is disconnected is listed and nothing else calls it. |
| [0018](../project/decisions/0018-fncli-dev-ops-tool.md) | fncli as a dev and ops tool | Scope stays small; models are imported, not copied. |
| [0019](../project/decisions/0019-gitea-port-4000-and-localhost-forward.md) | Gitea on port 4000, localhost forward | In-cluster versus host URL translation. |
| [0020](../project/decisions/0020-tilt-dev-loop.md) | Tilt dev loop | Dev only; the chart does not depend on it. |
| [0021](../project/decisions/0021-nexus-api-owns-the-record-and-the-rules.md) | nexus-api owns the record and the rules | Dagster asks and acts; the launcher fails or launches as the config answer says. |
| [0022](../project/decisions/0022-task-isolation.md) | Task isolation: storage, secrets, namespace and network | Each part separates what is built from what is decided and not built; the NetworkPolicy is built. |
| [0023](../project/decisions/0023-fastapi-replaces-flask.md) | FastAPI replaces Flask: nexus-api owns the deploy, the migrations and the names | One baseline migration, regenerated from the models; the extras were left out on purpose (open questions). |
| [0024](../project/decisions/0024-github-app-tokens-minted-by-the-backend.md) | Short-lived git tokens, minted by the backend (GitHub App and Gitea OAuth2) | The node mints its own git tokens; fncli and the sensors use them, no long-lived tokens in env. |
| [0025](../project/decisions/0025-fncli-bootstrap-files-diff-apply-delete.md) | fncli configures a node from bootstrap files: diff, apply, delete | Replaces about 22 env-driven setup and teardown commands; no secret values in the files. |
| [0026](../project/decisions/0026-apply-is-additive-delete-is-a-soft-delete.md) | Apply is additive; delete is a soft delete through nexus-api | Never `?force=true`: a resource another project still uses is skipped and reported. |
| [0027](../project/decisions/0027-bootstrap-files-split-by-stage-of-use.md) | Bootstrap files are split by stage of use, and the node target is separate | Globals, projects and triggers in their own files; the node and defaults in a per-user context file. |
| [0028](../project/decisions/0028-experiments-own-their-database-seed-image-and-dataset-file.md) | Projects own their database, seed, image and dataset file (the record says experiments) | `fncli project setup` checks the dataset's names against the chart values before it applies. |
| [0029](../project/decisions/0029-images-are-built-with-docker-buildx-bake.md) | Images are built with docker buildx bake | One bake file at the root and one per project; `mise run build`, `image`, `images-release`. |
| [0030](../project/decisions/0030-fncli-demo-only-walks-the-pull-request-process.md) | the demo command only walks the pull request process | Setup and cleanup are `kubectl apply` and `kubectl delete` of the node config; the demo checks the node matches first. |
| [0028](../project/decisions/0028-experiments-own-their-database-seed-image-and-dataset-file.md) | Experiments own their database, seed, image and dataset file | `fncli project setup` checks the dataset's names against the chart values before it applies. |
| [0029](../project/decisions/0029-images-are-built-with-docker-buildx-bake.md) | Images are built with docker buildx bake | One bake file at the root and one per project; `mise run build`, `image`, `images-release`. |
| [0030](../project/decisions/0030-fncli-demo-only-walks-the-pull-request-process.md) | the demo command only walks the pull request process | Setup and cleanup are `apply` and `delete`; the demo checks the node matches first. |
| [0033](../project/decisions/0033-running-behind-a-tls-intercepting-proxy.md) | Running behind a TLS-intercepting proxy | One script checks the proxy and CA and writes only generated, gitignored env and values files that hand-edited ones override; image builds get the CA as a build secret. |
| [0032](../project/decisions/0032-declarative-node-config-through-an-operator.md) | Kubernetes Nexus Operator | Providers, secrets, repositories, datasets and projects described in YAML instead of env files; on a node they become custom resources a Python operator syncs to nexus-api, so a revert removes config too. |
| [0039](../project/decisions/0039-fednode-shared-package.md) | Fednode shared package | One package, `fednode`, holds the transport, the clients, the shared settings and fncli for every service; settings read env names from their path; supersedes 0038. |
| [0035](../project/decisions/0035-api-authorization-oidc-authentication.md) | API authorization, OIDC authentication | An OIDC provider signs people in and supplies a user id, one node role and groups; nexus-api decides every access per record from its own database. |
| [0037](../project/decisions/0037-cedar-authorization-grants-and-policies.md) | Cedar Authz Grants | A `grants` table per record (owner, read, write, execute, assign, optional expiry); Cedar policies say what each allows; every route declares an `Access` check. |
| [0031](../project/decisions/0031-gitops-deployment-with-flux.md) | GitOps Flux Deployment | OpenTofu only for infrastructure we own; versioned OCI releases; Flux in each site's cluster reads a client-owned deployment repository; rollback by Flux or git revert. |
| [0036](../project/decisions/0036-keycloak-authentication-roles-and-system-accounts.md) | Roles and Accounts | Keycloak is the provider shipped; six fixed realm roles; kc-init creates the system accounts; SuperUser bypasses grants, not the application's rules. |
| [0044](../project/decisions/0044-security-scanning-and-version-pinning.md) | Security Scanning and Version Pinning | Every version locked to a hash and one bot proposing bumps; Trivy, Gitleaks, Semgrep, zizmor and actionlint picked over their alternatives; MegaLinter runs them report-only from one pinned image, then each gate is turned on. |


## Other docs by topic

Architecture ([docs/architecture](architecture/)):

- [entities.md](architecture/entities.md): schema (ER), the two inheritance trees, trigger state, task status, result step.
- [flows.md](architecture/flows.md): end to end flow, ingest and fan-out, component and network view, sensor and job inventory.
- [revoke-and-enabled.md](architecture/revoke-and-enabled.md): the two flags, what each state does, soft delete, Secrets, known limits.
- [sensors/README.md](architecture/sensors/README.md): one doc per Dagster sensor with a flow chart (the status mirrors are grouped), plus the shared sensor helpers.

Research ([project](../project/)):

- [auth-mvp-plan.md](../project/auth-mvp-plan.md): research on user, admin and system tiers; not built.

Testing and open items:

- [fednode/tests/e2e/README.md](../fednode/tests/e2e/README.md): how to run the live-cluster end-to-end suites.
- The mirror service is developed on branch `moonshot/gitea-mirror`.

2.x user and operator docs ([docs/versions/2.x/docs](versions/2.x/docs/)):

- [Architecture](versions/2.x/docs/Architecture.md): the components, the life of a task, the state machines and how deployment works, with diagrams.
- [Design decisions](versions/2.x/docs/Design-Decisions.md): every ADR by theme, with its decision, reason and trade-off in a sentence each.
- [Security and governance](versions/2.x/docs/Security-And-Governance.md): where analysis runs, what leaves the node, who approves it, and what the node does not do.
- [Authentication](versions/2.x/docs/Authentication.md): Keycloak, OIDC tokens, roles and system accounts.
- [FedNode tooling](versions/2.x/docs/FedNode.md): fncli, shared settings and component databases.
- [Continuous integration](versions/2.x/docs/CI.md): workflow triggers, area checks and merge-queue behavior.

- These pages are published with MkDocs to GitHub Pages, per branch and version (`docs.yml`). The GitHub wiki is the frozen 1.x docs and nothing syncs to it.

Operations:

- [Deploy: Core](versions/2.x/docs/Deploy-Core.md), [k8s/federated-node/README.md](../k8s/federated-node/README.md): install and chart values.
- [fednode/cli/README.md](../fednode/cli/README.md): the fncli tool.

## Suggested reading order

1. The wiki's [Architecture](versions/2.x/docs/Architecture.md) and [Design decisions](versions/2.x/docs/Design-Decisions.md): the system in diagrams and every decision in a line, before the records themselves. [Security and governance](versions/2.x/docs/Security-And-Governance.md) for what happens to data.
2. This guide and [entities.md](architecture/entities.md): the schema and the three state machines.
3. ADRs [0001](../project/decisions/0001-polymorphic-triggers.md), [0002](../project/decisions/0002-task-spec-and-derivation.md), [0003](../project/decisions/0003-task-status-written-by-run-status-sensors.md), [0004](../project/decisions/0004-polymorphic-result-and-forward-only-state.md) and [0005](../project/decisions/0005-state-transition-tables.md): triggers, tasks, results and who writes which state.
4. ADRs [0006](../project/decisions/0006-global-resources-and-project-resources.md) to [0009](../project/decisions/0009-task-pinned-to-its-configuration.md): global resources and their project resources, secrets, the two flags and soft delete, and task pinning. [revoke-and-enabled.md](architecture/revoke-and-enabled.md) shows what each flag does to each resource.
5. ADRs [0010](../project/decisions/0010-git-api-protocol-and-factory.md) to [0013](../project/decisions/0013-results-delivered-as-branch-and-pull-request.md): the git side, pull requests and cursors, and delivery.
6. [flows.md](architecture/flows.md): the whole path from a merged pull request to a results pull request.
7. ADRs [0014](../project/decisions/0014-dagster-pipeline-ops-sensors-and-retries.md) and [0015](../project/decisions/0015-run-keys-retries-and-results-pr-sync.md) and the sensor and job inventory in [flows.md](architecture/flows.md#sensor-and-job-inventory): run keys, retries, the launcher rules. Then the [sensors docs](architecture/sensors/README.md), one per sensor.
8. ADRs [0016](../project/decisions/0016-pydantic-dto-layer.md) to [0020](../project/decisions/0020-tilt-dev-loop.md) as needed: DTOs, the detached authorization, and the tooling (fncli, Gitea, Tilt). [0021](../project/decisions/0021-nexus-api-owns-the-record-and-the-rules.md): who owns the rules. [0022](../project/decisions/0022-task-isolation.md): how a task is isolated, and what is still to build. [0023](../project/decisions/0023-fastapi-replaces-flask.md): why FastAPI replaced Flask, and what nexus-api owns. [0025](../project/decisions/0025-fncli-bootstrap-files-diff-apply-delete.md) to [0030](../project/decisions/0030-fncli-demo-only-walks-the-pull-request-process.md): how fncli sets up a dev node from files, and how images are built.
9. ADRs [0035](../project/decisions/0035-api-authorization-oidc-authentication.md), [0036](../project/decisions/0036-keycloak-authentication-roles-and-system-accounts.md) and [0037](../project/decisions/0037-cedar-authorization-grants-and-policies.md): sign-in, the node roles, and grants checked by Cedar policies. [0031](../project/decisions/0031-gitops-deployment-with-flux.md) and [0032](../project/decisions/0032-declarative-node-config-through-an-operator.md): how a site deploys and configures its node from git. [0033](../project/decisions/0033-running-behind-a-tls-intercepting-proxy.md), [0039](../project/decisions/0039-fednode-shared-package.md) and [0044](../project/decisions/0044-security-scanning-and-version-pinning.md) as needed: the proxy, the shared package, and scanning and pinning.
