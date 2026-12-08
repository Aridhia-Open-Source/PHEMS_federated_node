# Flows and components

How a merged pull request becomes a task, a run, and a results pull request. Decisions: [index](../../project/decisions/README.md). Entities and states: [entities.md](entities.md). The detail is in [0011](../../project/decisions/0011-pull-requests-stored-once-fan-out-and-cursors.md) (pull requests, fan-out, cursors), [0005](../../project/decisions/0005-state-transition-tables.md) (state tables) and [0014](../../project/decisions/0014-dagster-pipeline-ops-sensors-and-retries.md) (the Dagster pipeline).

## End to end

```mermaid
flowchart TD
    A([PR merged in the trigger repository]) --> B["git_pull_request_ingest_sensor (one cheap check per repository)"]
    B -->|"RunRequest per repository with new PRs"| B2["ingest_pull_requests_job"]
    B2 -->|"POST /global/repositories/triggers/id/pull_requests"| S[("pull request stored once, with its changed files")]
    S -->|"fan-out to each active assignment"| F["PullRequestTrigger per assignment: UNKNOWN (non-matching project resources are skipped)"]
    F --> C[git_pull_request_evaluate_sensor]
    C -->|"RunRequest per assignment with UNKNOWN PRs"| D[evaluate_repository_pull_requests_job]
    D -->|"several files or invalid spec"| I2[trigger REJECTED + state_cause]
    D -->|"valid spec: POST .../pull_requests/n/task"| E[trigger YIELDED + Task PENDING]
    E --> F[task_launcher_sensor]
    F -->|"RunRequest task/id/attempt"| G[k8s_pipes_job]
    G -->|"launches"| P[[task pod in the task namespace, artifacts volume]]
    G --> H["run-status sensors (QUEUED, RUNNING, SUCCESS, FAILED, CANCELED)"]
    H -->|"PATCH /projects/{project_id}/tasks/id"| T[Task status mirrors the run]
    G -->|"run SUCCESS"| J[task_results_delivery_sensor]
    J -->|"RunRequest deliver/task/attempt"| K[deliver_results_job]
    K -->|"zip, spec.json, run.json pushed to a branch"| L["result PUSHED, state DELIVERED"]
    L --> N[results_pull_request_sync_sensor]
    N -->|"open_results_pull_request_job (while the sensor runs)"| M[result OPENED]
    M --> N
    N -->|"sync_results_pull_requests_job"| O{provider state}
    O -->|merged| Q([result MERGED])
    O -->|closed| R([result CLOSED])
    O -->|open| M
```

Every sensor runs unless the node setting `sensor.<name>` turns it off (the `settings_sync` sensor applies it; `fncli stop-sensor` / `start-sensor` write it), in any order (the reconcile sensor repairs a task status a run-status sensor missed; [0014](../../project/decisions/0014-dagster-pipeline-ops-sensors-and-retries.md), [0015](../../project/decisions/0015-run-keys-retries-and-results-pr-sync.md)). The delivery job only runs after a task run succeeds and stops at the push; a failed delivery is relaunched by `results_delivery_retry_sensor`. The results pull request is opened by `results_pull_request_sync_sensor`; a node that wants push-only turns that sensor off and the result stays `PUSHED` (a result is always a pull request result, the sensor only pauses that step, and the results PR is the review gate). Run keys carry a retry slot (`DAGSTER_SENSORS_RETRY_INTERVAL_SECONDS`, default 60 s), so a failed run is retried at most once per interval; see [0015](../../project/decisions/0015-run-keys-retries-and-results-pr-sync.md).

## Global resources and assignments

Secrets, datasets, git providers, trigger repositories and results repositories belong to no project ([0006](../../project/decisions/0006-global-resources-and-project-resources.md)). They are created once, with `POST`, at `/global/secrets`, `/global/datasets`, `/global/providers`, `/global/repositories/triggers` and `/global/repositories/results` (admin only), then assigned to a project with `PUT /projects/<id>/secrets/<label>`, `/projects/<id>/datasets/<id>`, `/projects/<id>/repositories/triggers/<id>` or `/projects/<id>/repositories/results/<id>`, where the id is the global resource's, never the project resource row's. `PUT` assigns (201 the first time, 200 after, replacing the project's settings), `PATCH` changes some, `DELETE` unassigns, and `GET` lists the collection or reads one project resource. The project resource holds what is per project: `watch_dir` and `base_branch` for a trigger repository, with a cursor set when it is assigned (after the latest pull request stored, or at the project resource's creation when none is) that no request changes, `target_dir` for the results repository, and the `enabled` and `revoked` flags. An assignment is active when `enabled` and not `revoked`; only an active one is used. The first dataset assigned becomes the project's default, and a project has one results repository.

- There is no cross-project list. The ingest sensor reads `GET /global/repositories/triggers?pollable=true`, the enabled repositories on an enabled provider with an enabled secret (project resources do not matter), each carrying the `pr_cursor` to poll from. The evaluate sensor loops over enabled projects and reads `GET /projects/<id>/repositories/triggers` for each.
- A task runs only on an active dataset assignment. The launcher fails a PENDING task, with the cause in the task's `state_cause`, when something it uses is revoked or deleted ("revoked: ..."), its configuration changed since it was created, its dataset assignment is inactive or its dataset's secret is disabled (an error while checking a task leaves it PENDING for the next tick); a manual retry (which clears it) launches it once the cause is gone. Delivery to a revoked or deleted results assignment records a `REVOKED` result (final, nothing delivered); to a disabled one it records "results resource switched off", FAILED, which the retry sensor delivers once the project resource is active again. Neither raises.
- `revoked` is admin only and takes effect at once. The one rule left is that a project's results repository is assigned only while the project is disabled (409 otherwise); a new project is disabled. `DELETE` is a soft delete (`deleted_at`): the row is gone from the API (404, not listed) and the project resources under it are revoked and deleted, so a task in flight gets a `REVOKED` result when it delivers. A dataset or repository with live project resources is a 409 listing the projects unless `?force=true`. A deleted name is free to create again.

## Ingest and fan-out

A merged pull request is stored once per global trigger repository, whatever the number of projects watching it.

1. The ingest sensor checks each repository of `GET /global/repositories/triggers?pollable=true` once with its own secret, from the repository's `pr_cursor` (the latest stored `merged_at`; a repository with nothing stored starts at its own creation). A repository with nothing new launches nothing; one with new pull requests gets a run of `ingest_pull_requests_job` (run key: repository, cursor and the retry slot, so a failed run is retried by a later tick at most once per retry interval; a repository with a run in flight is skipped). The run reads the repository again for a fresh cursor and each pull request's base branch and changed files (a repeated path is dropped).
2. The run posts them in batches of up to 100 to `POST /global/repositories/triggers/<id>/pull_requests`. The backend stores each pull request and its files (a repeated number keeps its first facts) and answers `{created, existing}`.
3. Fan-out creates a trigger for every active assignment of the repository whose project is enabled and not revoked, from the stored data. The pull request must be after the assignment's cursor. A pull request that does not add a `.json` file under `watch_dir`, or whose base branch differs, is skipped for that assignment (logged) and gets no trigger; every other one is UNKNOWN. Only an UNKNOWN trigger can get a task (`POST .../pull_requests/<n>/task` returns 409 for a REJECTED trigger or an inactive project resource). A unique constraint on `(assignment, pull request)` settles races.
4. By default there is no backfill. When an assignment is enabled or un-revoked, or its project, repository or provider is switched back on, its cursor moves to now: pull requests merged while it was inactive are stored but get no trigger. A project can ask for a backfill when it is enabled (`PATCH /projects/<id>` with `{"enabled": true, "backfill": true}`, only for a disabled project): the cursors stay and the triggers of the pull requests stored while it was off are created. A change of `watch_dir` or `base_branch` is forward only.
5. Ingest does not skip a disabled project, as one poll serves every project. A disabled or revoked project gets no new triggers and no task, from the API or a pull request (409). The launcher leaves a disabled project's PENDING tasks until it is enabled.

## Sequence across fncli, backend, Dagster and the git host

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Developer
    participant CLI as fncli
    participant Git as Gitea / GitHub
    participant BE as Backend API
    participant DG as Dagster (daemon + run pods)
    participant K8s as Kubernetes

    Dev->>CLI: gitea setup -f config/gitea.yaml -f config/e2e/fn-dev.yaml
    CLI->>Git: create repos and OAuth apps (Gitea, via localhost:4000)
    CLI->>K8s: store the OAuth credentials in the NodeSecrets' Secrets
    Dev->>K8s: kubectl apply -f config/ (GitProvider, NodeSecret, Repository, Dataset, Project)
    K8s->>BE: the nexus operator syncs them: secrets, repositories, dataset, project and its assignments
    Dev->>CLI: start-sensor all
    CLI->>DG: GraphQL start sensors (3000)
    Dev->>CLI: open-pr --merge
    CLI->>Git: branch, commit spec file, PR, merge

    loop every 30 s while sensors run
        DG->>BE: list the pollable trigger repositories
        DG->>K8s: read each repository's token
        DG->>Git: list closed pulls since the repository cursor, once per repository
        DG->>Git: base branch and changed files of each new pull request
        DG->>BE: POST global repository pull requests
        BE->>BE: store once, fan out a trigger per active assignment
    end
    DG->>BE: list each enabled project's resources, then the UNKNOWN pull requests of each
    DG->>Git: spec file named by the trigger's spec_files, at the merge commit
    DG->>BE: POST pull request task (YIELDED) or PATCH REJECTED
    DG->>BE: GET /tasks, the PENDING tasks of enabled projects
    DG->>BE: get the project's dataset assignment, must be active
    DG->>BE: POST the run's Secret and ConfigMap (the backend makes them, returns their names)
    DG->>K8s: k8s_pipes_job starts the task pod
    DG->>BE: PATCH task QUEUED, RUNNING, SUCCESS (the backend deletes the run's Secret and ConfigMap on SUCCESS, FAILED or CANCELED)
    DG->>BE: POST /projects/<id>/results (task, global results repository id)
    DG->>Git: clone results repository, push branch with results.zip, spec.json, run.json
    DG->>BE: PATCH result PUSHED, state DELIVERED
    DG->>Git: list the results repository's PRs (sync sensor), none for the branch
    DG->>Git: open PR from branch (open_results_pull_request_job)
    DG->>BE: PATCH result OPENED (number, url)
    Dev->>CLI: merge-results-pr
    CLI->>Git: merge results PR
    DG->>Git: get PR state (sync sensor)
    DG->>BE: PATCH result MERGED (merged_at, merge_commit_sha)
```

## Components and network

```mermaid
flowchart LR
    subgraph Host["Developer host (WSL)"]
        FN["fncli"]
        TILT[Tilt]
        REG[("registry localhost:5001")]
        FWD["port-forwards: backend 5000, Dagster UI 3000, Gitea 4000, Postgres 5432, datasets DB 5433, Keycloak 8080"]
    end
    subgraph Kind["kind cluster kind-fn"]
        subgraph FNNS["namespace fn"]
            BE["nexus-api (FastAPI, port 5000)"]
            DB[(Postgres db)]
            GITEA["Gitea service gitea.fn.svc:4000"]
            DWS[Dagster webserver]
            DD[Dagster daemon]
            CS["Code server dagster-fn gRPC"]
            RUN["Run pods: k8s_pipes_job, deliver_results_job (image dagster-fn:tilt-run)"]
            VOL[("artifacts volume")]
        end
        TNS["Task pods (task namespace)"]
        KC["Keycloak (namespace keycloak)"]
        DDB[("Datasets db (namespace experiments)")]
    end
    EXT[GitHub API]

    TILT -->|builds, live update| REG
    REG --> BE
    REG --> CS
    REG --> RUN
    FN -->|"localhost:5000"| FWD
    FN -->|"localhost:4000 (fn.svc translated)"| FWD
    FN -->|":3000 GraphQL"| FWD
    FWD --> BE
    FWD --> GITEA
    FWD --> DWS
    BE --> DB
    BE -->|validates tokens| KC
    DD -->|"sensors, API calls"| BE
    DD -->|"clone, API gitea.fn.svc:4000"| GITEA
    DD -->|launches| RUN
    DD --> CS
    RUN -->|"PATCH results, git push"| BE
    RUN --> GITEA
    RUN --> TNS
    RUN --- VOL
    TNS --- VOL
    TNS --> DDB
    DD -.->|"provider github"| EXT
    RUN -.->|"provider github"| EXT
```

The run pod (not the daemon) delivers results because it mounts the artifacts volume. Task pods run in `DAGSTER_TASK_NAMESPACE` (default: the release namespace). GitHub is reached over its API only when a repository's provider is `github`.

## Sensor and job inventory

The 12 sensors have `default_status=STOPPED` (`fnDagster.sensors.initialStatus`) and one minimum interval, 30 s by default (`fnDagster.sensors.minIntervalSeconds`, env `DAGSTER_SENSORS_MIN_INTERVAL_SECONDS`; the dev values use 5). See [0014](../../project/decisions/0014-dagster-pipeline-ops-sensors-and-retries.md).

| Name | Kind | Watches / reads | Launches or writes | Defined in |
|---|---|---|---|---|
| `git_pull_request_ingest_sensor` | sensor | pollable trigger repositories (enabled, enabled provider and secret), provider pulls (once per repository); launches `ingest_pull_requests_job` per repository with new PRs | the job calls `POST /global/repositories/triggers/<id>/pull_requests`, which stores the pull requests and fans out triggers (UNKNOWN, none for a non-matching project resource) | `sensors/git/__init__.py`, `pr_ingest.py`, `ingest_job.py` |
| `git_pull_request_evaluate_sensor` | sensor | UNKNOWN pull requests of enabled projects, per active project resource | `evaluate_repository_pull_requests_job` per assignment, unless one is in flight | `sensors/git/pr_evaluate.py` |
| `evaluate_repository_pull_requests_job` | job (max 3 concurrent) | UNKNOWN PRs, spec at merge commit | task (YIELDED), or REJECTED with cause; op retries 3x | `sensors/git/evaluate_job.py` |
| `task_launcher_sensor` | sensor | PENDING tasks of enabled projects, their task configuration and dataset assignment | `k8s_pipes_job` run, key `task/<id>/<attempt>`, tag `trigger=task`; a task that uses something revoked, whose configuration changed, whose dataset assignment is inactive or whose dataset's secret is disabled is failed with a `state_cause` instead | `sensors/task/launcher.py` |
| `k8s_pipes_job` | job | task spec and dataset (run config) | task pod, artifacts | `definitions/jobs.py`, `pipes.py` |
| `task_queued_sensor`, `task_started_sensor`, `task_success_sensor`, `task_failure_sensor`, `task_canceled_sensor` | run-status sensors on `k8s_pipes_job` | runs tagged `trigger=task` | `PATCH /tasks/<id>` status, run id, times | `sensors/task/run_status.py` |
| `task_results_delivery_sensor` | run-status sensor (SUCCESS) on `k8s_pipes_job` | succeeded task runs | `deliver_results_job`, key `deliver/<task>/<attempt>`, tags `trigger=delivery`, `delivery_task_id` | `sensors/task/delivery.py` |
| `results_delivery_retry_sensor` | sensor | results in state FAILED at a non-final step, project resource active, fewer than `DAGSTER_DELIVERY_MAX_ATTEMPTS` (5) attempts | `deliver_results_job`, key `deliver-retry/<result>/<slot>`, same tags as the delivery sensor, unless one is in flight | `sensors/task/delivery.py` |
| `deliver_results_job` | job (run pod) | artifacts volume, task, the project's results repository assignment | pushed branch, result PUSHED with state DELIVERED (no pull request) | `delivery/results.py`, `git_push.py` |
| `results_pull_request_sync_sensor` | sensor | results PUSHED or OPENED (inactive assignments still resolve), and one list of the provider's pull requests per results repository | `open_results_pull_request_job` per PUSHED result with no pull request, `sync_results_pull_requests_job` per result whose pull request exists and differs, unless in flight | `sensors/task/pull_request_sync.py` |
| `open_results_pull_request_job` | job | the result, its branch and the task's pinned base branch (run config) | results PR, result OPENED, number, url | `sensors/task/pull_request_sync.py` |
| `sync_results_pull_requests_job` | job | the patch the sensor found (run config) | result OPENED, MERGED or CLOSED, number, url, merge fields | `sensors/task/pull_request_sync.py` |
| `noop_job` | job | nothing | smoke test of the code location and run launcher | `definitions/jobs.py` |
