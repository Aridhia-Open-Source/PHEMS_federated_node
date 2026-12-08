# Sensors

One document per sensor. Wider picture: [flows.md](../flows.md). Entities and states: [entities.md](../entities.md). Decisions: [0014](../../../project/decisions/0014-dagster-pipeline-ops-sensors-and-retries.md) (the pipeline), [0011](../../../project/decisions/0011-pull-requests-stored-once-fan-out-and-cursors.md) (pull requests and cursors), [0005](../../../project/decisions/0005-state-transition-tables.md) (the 409s), [0015](../../../project/decisions/0015-run-keys-retries-and-results-pr-sync.md) (run keys).

## What a sensor is here

A Dagster sensor is a function the Dagster daemon calls on a timer (a tick). It reads the backend, sometimes the git provider, and then asks Dagster to launch a run of a job (a run request), patches the backend, or skips. A run-status sensor does not poll a list: each tick it reacts to the runs that reached its status.

A sensor keeps no state of its own. The state is in the backend (pull requests, tasks, results) and in Dagster (runs and run keys).

All sensors are registered by `dagster/app/definitions/__init__.py`, which takes `SENSORS` and `JOBS` from `sensors/__init__.py`, which joins `sensors/git/__init__.py`, `sensors/task/__init__.py` and `sensors/settings_sync.py`. That is 13 sensors and 4 jobs of their own, plus `k8s_pipes_job`. The node settings decide which of them run: [settings-sync](settings-sync.md).

| Sensor | Kind | Launches or writes | Document |
|---|---|---|---|
| `git_pull_request_ingest_sensor` | interval | `ingest_pull_requests_job` | [pr-ingest](pr-ingest.md) |
| `git_pull_request_evaluate_sensor` | interval | `evaluate_repository_pull_requests_job` | [pr-evaluate](pr-evaluate.md) |
| `task_launcher_sensor` | interval | `k8s_pipes_job`, or fails a task | [task-launcher](task-launcher.md) |
| `task_queued_sensor`, `task_started_sensor`, `task_success_sensor`, `task_failure_sensor`, `task_canceled_sensor` | run status | patches the task's status | [run-status](run-status.md) |
| `task_reconcile_sensor` | interval | patches the task's status from its run's current status | [task-reconcile](task-reconcile.md) |
| `task_results_delivery_sensor` | run status (`SUCCESS`) | `deliver_results_job` | [run-status](run-status.md) (the job: [results-delivery](results-delivery.md)) |
| `results_delivery_retry_sensor` | interval | `deliver_results_job` | [results-delivery](results-delivery.md) |
| `results_pull_request_sync_sensor` | interval | `open_results_pull_request_job`, `sync_results_pull_requests_job` | [results-pr-sync](results-pr-sync.md) |
| `settings_sync` | interval, always on | starts and stops the other sensors from their node settings (the chart default when a sensor has none) | [settings-sync](settings-sync.md) |

Shared helpers (`BaseSensor`, `run_key`, `run_in_flight`, the launching tick loop): [base](base.md).

## From a merged pull request to delivered results

```mermaid
flowchart TD
    A([Pull request merged in a trigger repository]) --> B["git_pull_request_ingest_sensor"]
    B -->|"RunRequest per repository with new pull requests"| C["ingest_pull_requests_job"]
    C -->|"POST /global/repositories/triggers/id/pull_requests"| D[("Pull request stored once")]
    D -->|"backend fan-out"| E["Trigger UNKNOWN for each matching ProjectTriggerRepository"]
    E --> F["git_pull_request_evaluate_sensor"]
    F -->|"RunRequest per project resource with UNKNOWN pull requests"| G["evaluate_repository_pull_requests_job"]
    G -->|"no valid spec"| H(["Trigger REJECTED"])
    G -->|"valid spec"| I["Trigger YIELDED, task PENDING"]
    I --> J["task_launcher_sensor"]
    J -->|"a rule fails"| L(["Task FAILED with a state_cause"])
    J -->|"RunRequest task/id/attempt"| K["k8s_pipes_job: the task pod"]
    K --> M["Run-status sensors patch the task"]
    K -.->|"a missed event"| T["task_reconcile_sensor patches the task"]
    K -->|"run SUCCESS"| N["task_results_delivery_sensor"]
    N -->|"RunRequest deliver/task/attempt"| O["deliver_results_job"]
    O -->|"branch pushed"| P["Result PUSHED, state DELIVERED"]
    O -->|"delivery failed"| Q["results_delivery_retry_sensor"]
    Q -->|"RunRequest deliver-retry/result/slot"| O
    P --> R["results_pull_request_sync_sensor"]
    R -->|"open_results_pull_request_job (while the sensor runs)"| U["Result OPENED"]
    U --> R
    R -->|"sync_results_pull_requests_job"| S(["Result MERGED or CLOSED"])
```

## Settings every sensor shares

Read once, when the code location loads (`dagster/app/config.py`).

| Setting | Default | Effect |
|---|---|---|
| `DAGSTER_SENSORS_INITIAL_STATUS` | `STOPPED` | Status of a sensor Dagster has not seen before, until the first `settings_sync` tick sets it from its node setting. |
| `SENSORS_CONFIG` | `{"defaults": {"enabled": true, "minIntervalSeconds": 30}, "sensors": {}}` | The chart's `fnDagster.sensors`: each sensor's minimum seconds between ticks and whether it is enabled when it has no setting. A sensor named under `sensors` overrides the defaults. See [settings-sync](settings-sync.md). |
| `DAGSTER_SENSORS_RETRY_INTERVAL_SECONDS` | 60 | Length of the run key slot: a failed run is retried at most once per interval. See [base](base.md). |
| `DAGSTER_DELIVERY_MAX_ATTEMPTS` | 5 | Failed delivery attempts after which the retry sensor gives up. |

## `enabled` and `revoked`

A GlobalResource (a `Dataset`, `TriggerRepository`, `ResultsRepository` or `GitProvider`) and a ProjectResource (a project's own row for one: `ProjectDataset`, `ProjectTriggerRepository`, `ProjectResultsRepository`) each have two flags. A project has them too.

- `enabled`: switched on or off. A person does it.
- `revoked`: access withdrawn. Only an admin sets it, and it takes effect at once. It never changes `enabled`, so a re-grant restores the old state.
- Active: enabled and not revoked, at the project resource, the GlobalResource and (for repositories) the GitProvider.
- A deleted project resource or GlobalResource counts as revoked.

| Sensor | Projects it looks at | What it leaves out |
|---|---|---|
| ingest | none | a TriggerRepository or GitProvider that is disabled or revoked, or a disabled secret, is not polled |
| evaluate | enabled projects (a revoked one is still listed) | project resources that are not active |
| task launcher | enabled projects (a revoked one is still listed) | it fails a task that uses anything revoked, whose configuration changed, or whose dataset is not active or has a disabled secret |
| run-status sensors | any | nothing: they follow runs |
| task reconcile | enabled projects | tasks of a disabled project, and tasks that are finished |
| delivery retry | all projects | results whose project resource is not active, and results at a final step |
| results pull request sync | all projects | nothing |
