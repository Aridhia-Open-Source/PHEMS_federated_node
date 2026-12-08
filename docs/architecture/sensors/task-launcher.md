# Task launcher

Sensor `task_launcher_sensor` (`TaskLauncherSensor`) and the job it launches, `k8s_pipes_job`. Code: `dagster/app/definitions/sensors/task/launcher.py`, `task/__init__.py`, `definitions/jobs.py`, `pipes.py`, `run_config.py`. Index: [README](README.md).

## 1. Purpose

Launches a run of `k8s_pipes_job` for each PENDING task of an enabled project, whether a merged pull request or the API created it. For each task it makes one call to nexus-api, which decides. nexus-api owns the rules ([0021](../../../project/decisions/0021-nexus-api-owns-the-record-and-the-rules.md)): it fails a task with the cause itself, or answers with what the run needs, and the launcher launches it.

## 2. When it runs

- Interval sensor, at most once per its minimum interval, from the chart (`fnDagster.sensors`, 30 s by default).
- On unless the node setting `sensor.<name>` is disabled (`enabled: false`) ([settings-sync](settings-sync.md)).
- Its run key has no retry slot: `task/<task id>/<attempt>`. See [base](base.md).

## 3. What it calls

| Call | Filter or note |
|---|---|
| `GET /tasks` | `status=PENDING&project_enabled=true`, all pages of 100: the PENDING tasks of all enabled projects, by id, one list per tick whatever the number of projects. A revoked project is still enabled, so its tasks are listed. Each task carries its `project_id`, which the launch call uses. |
| `POST /projects/{id}/tasks/{task}/launch` | One per task. The decision: `outcome` (`launch` or `fail`) and `cause`. On `fail` nexus-api has moved the task to `FAILED` itself. On `launch` it writes nothing and returns the task (spec included) and its dataset with the secret reference, which the run config is built from. A task no longer `PENDING` is a 409: skipped. |

It considers the PENDING tasks of enabled projects; nexus-api filters them. Through nexus-api's decision it covers everything a task uses: the project, the TriggerRepository (the project resource, the GlobalResource, its GitProvider), the Dataset (the ProjectDataset and the GlobalResource) and the ResultsRepository (the same three levels). It does not call the git provider.

## 4. Flow chart

```mermaid
flowchart TD
    A([Tick]) --> B["GET /tasks?status=PENDING&project_enabled=true"]
    B --> C["Tasks of all enabled projects"]
    C --> D{"Next task?"}
    D -->|"none left"| Z{"Anything launched?"}
    D -->|yes| E["POST the task's launch"]
    E -->|error| ERR["Log it. The task stays PENDING for the next tick."]
    ERR --> D
    E -->|409| D
    E --> F{"outcome"}
    F -->|"fail (nexus-api moved the task to FAILED)"| D
    F -->|launch| L["Yield RunRequest task/task_id/attempt with the run config built from the response"]
    L --> D
    Z -->|yes| Y([Done])
    Z -->|no| X["SkipReason: No pending tasks found"]
```

## 5. What it produces

| Output | Value |
|---|---|
| Run request | job `k8s_pipes_job`, one per launchable PENDING task |
| Run key | `task/<task id>/<attempt>` |
| Tags | `trigger=task`, `task_id`, `attempt`, `project_id`, `project` (the name) |
| Run config | `k8s_pipes_op: {env, docker_image, dataset}` from the task spec; the dataset (name, host, port, type, schemas, secret reference) comes in the launch response and is left out when the task has none |
| Task write | None. On a failure nexus-api sets `status=FAILED` and `state_cause`, cut to 1024 characters |
| Skip | `SkipReason("No pending tasks found.")` when nothing launched, even if some tasks were failed |

The launcher moves no task and writes nothing. The [run-status sensors](run-status.md) do once Dagster has the run, and until then the same request is yielded again each tick; the run key makes Dagster ignore it.

The job: `k8s_pipes_job` has one op, `k8s_pipes_op`. It starts the task pod from the task's image in the task namespace, with the task's env, the dataset's connection details, and a folder on the artifacts volume named after the run id (`ARTIFACT_PATH`).

## 6. Retries and failure handling

- The rules are final for that attempt. A failed task stays FAILED until a manual retry (`POST .../retry`), which sets it PENDING, adds one to `attempt` and clears `state_cause`. It then gets a new run key and launches once the cause is gone.
- An error while handling a task (the launch call fails) is logged. The task stays PENDING and is checked on the next tick. No run was created, so its run key is unused. One bad task does not stop the others.
- There is no retry slot and no in-flight check: one run per task attempt, de-duplicated by the run key. A run that fails is not relaunched; the task becomes FAILED through the status mirror.
- A failure while listing projects or tasks fails the tick.

## 7. How `enabled` and `revoked` change what it does

nexus-api's rules run in this order ([0021](../../../project/decisions/0021-nexus-api-owns-the-record-and-the-rules.md)); `Task.decide_launch` in `nexus/api/app/models/task.py` holds them. The first that applies fails the task.

| State | Effect |
|---|---|
| Project disabled | Not listed. Its PENDING tasks wait and launch once it is enabled. |
| Project revoked | Listed. Task FAILED, `revoked: project <name> (revoked)`. |
| TriggerRepository, its GitProvider or the ProjectTriggerRepository revoked | Task FAILED, `revoked: trigger repository ...`. Only for a task a pull request created. |
| Dataset, or the ProjectDataset (a deleted project resource counts), revoked | Task FAILED, `revoked: dataset ...`. |
| ResultsRepository, its GitProvider or the ProjectResultsRepository revoked or deleted | Task FAILED, `revoked: results repository ...`: its results could not be delivered. |
| Configuration changed since the task was created | Task FAILED, `task configuration changed since the task was created: ...`. A revoked cause wins over this one. |
| ProjectDataset or Dataset disabled | Not revoked, but not active: task FAILED, `Dataset <name> is not active in project <project>`. |
| Dataset secret disabled | Task FAILED, `The secret of dataset <name> is disabled`. |

Disabled (not revoked) triggers and results resources do not stop a launch. A disabled results resource is handled later, when the results are delivered.
