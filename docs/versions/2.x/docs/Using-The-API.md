# Using the API

This guide covers everyday interactions with the nexus-api of a Federated Node 2.x: logging in, what the routes are for, and the conventions they share. A researcher does not need the API to run a task: see the [Researcher guide](./Researcher-Guide).

Every node serves its own interactive reference at `/docs`, for example `https://fn.your-institution.example.com/docs`, and the same description as `openapi.json` (also in the repo's [nexus/api](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/tree/dagster-develop/nexus/api) folder). Treat those as the source of truth for request and response bodies.


## Setup

```sh
export FN=https://fn.your-institution.example.com
```


## Authentication

### Login

`/login` takes form fields, not JSON, and returns an access token (`token`) and a `refresh_token`:

```sh
TOKEN=$(curl --silent "$FN/login" \
    -F "username=your@email.com" \
    -F "password=yourpassword" | jq -r '.token')

AUTH=(-H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json")
```

The access token lasts 5 minutes; the refresh token lasts for the session (the chart value `token.life`, 8 hours by default).

### Refresh a token

Send the **refresh token** as the Bearer to get a new pair:

```sh
REFRESH=$(curl --silent "$FN/login" -F "username=your@email.com" -F "password=yourpassword" | jq -r '.refresh_token')
curl --silent -X POST "$FN/refresh_token" -H "Authorization: Bearer $REFRESH"
```

How sign-in works and who may do what is in [Sign-in and roles](./Sign-In-And-Roles) and [Granting access](./Granting-Access).


## The routes

| Area | Routes | Who |
|---|---|---|
| Health | `GET /health_check`, `GET /ready_check` | No login needed |
| Login | `POST /login`, `POST /refresh_token` | Anyone with an account |
| Global resources | `/global/secrets`, `/global/providers`, `/global/datasets`, `/global/repositories/triggers`, `/global/repositories/results` | Admin to create, change and revoke |
| Users | `/global/users` | Admin |
| Projects | `/projects`, `/projects/<id>` | Admin to create |
| Assignments | `/projects/<id>/datasets`, `.../secrets`, `.../repositories/triggers`, `.../repositories/results` | Admin |
| Tasks and results | `/projects/<id>/tasks`, `/projects/<id>/results` | Task rights. `GET /tasks` (every task) is admin |
| Node settings (which sensors run) | `/global/settings` | Read: admins and Dagster; change: a `NodeAdmin`, the operator, or a grant on the setting group (`/global/settings/groups`) |
| Health checks | `GET .../healthcheck` on the node, a project, and each resource | Admin |

The pattern for each kind of resource is the same: `GET` lists or reads, `POST` creates (globals), `PUT` assigns (to a project), `PATCH` changes, `DELETE` removes. The id in the URL of an assignment is the **global resource's id**, not the assignment's.


## Conventions

- **Enabled and revoked.** Every resource has an `enabled` flag, which anyone allowed to manage it can flip, and a `revoked` flag, which needs `write` on the resource (so never a `Users` account) and takes effect at once. Only a resource that is enabled and not revoked is used. See [Operations](./Operations#switch-things-on-and-off).
- **Soft delete.** `DELETE` hides the record and frees its name. A resource that projects still use gives a `409` that lists them.
- **Health checks.** A failing check is reported in the response body with a status of 200, never a 500, and never contains a secret value.
- **Secrets are write-only.** No call returns a secret's values or even its key names.
- **Unknown fields.** Some create bodies (a dataset, for example) ignore fields they do not know, so read a record back after creating it.
- **Bad input.** A body or parameter that does not fit the endpoint, or a name Kubernetes would refuse, is a `422`. A body that is not JSON, or a rule of the record that a request breaks, is a `400`. A move a record's state does not allow is a `409`.


## Users

Logins are Keycloak users. An admin creates and lists them through the API:

```sh
# Create a user. The response shows a temporary password, once.
curl -sS -X POST "$FN/global/users" "${AUTH[@]}" -d '{
  "email": "researcher@your-institution.example.com",
  "firstName": "Ada",
  "lastName": "Researcher",
  "role": "Users"
}' | jq

# List users, with their roles and whether they still have to set a password
curl -sS "$FN/global/users" "${AUTH[@]}" | jq
```

Only `email` is required. `username` defaults to the email, and `role` to `Users`. A user that already exists is a `400`.

The new user changes the temporary password with `PUT /global/users/reset-password` and the body `{"email": "...", "tempPassword": "...", "newPassword": "..."}`, which needs no login.

A user is a `Users` account, or an `Administrator` when the `SuperUser` or a `NodeAdmin` asks. The six roles, and what each may do, are in [Sign-in and roles](./Sign-In-And-Roles). The first admin (a `NodeAdmin`) is created at install time from `firstUserSecret` ([Auth setup](./Auth-Setup)).


## Datasets, repositories, projects

These are covered where you set them up:

- Dataset fields and checks: [Datasets](./Datasets).
- Switching things on and off: [Operations](./Operations#switch-things-on-and-off).


## Tasks

A task is normally created by a merged pull request, so there is no "submit" call to learn: see [Researcher guide](./Researcher-Guide). Through the API you look at tasks and manage them (admin):

```sh
# The tasks of a project, with their status
curl -sS "$FN/projects/$PROJECT_ID/tasks" "${AUTH[@]}" | jq

# One task
curl -sS "$FN/projects/$PROJECT_ID/tasks/$TASK_ID" "${AUTH[@]}" | jq

# The pull request that created it
curl -sS "$FN/projects/$PROJECT_ID/tasks/$TASK_ID/trigger" "${AUTH[@]}" | jq

# Its results delivery
curl -sS "$FN/projects/$PROJECT_ID/tasks/$TASK_ID/results" "${AUTH[@]}" | jq
```

`POST /projects/$PROJECT_ID/tasks` creates a task by hand. Its body is the `spec` of a pull request spec file ([Researcher guide](./Researcher-Guide)), `image`, `env`, `dataset`, `tags`, `config` and `compute`, plus a `name` and an optional `repository`; any other key is a `422`. Retry and cancel are not implemented: a failed task is run again by a new pull request.

A task's status is `PENDING`, `QUEUED`, `RUNNING`, `SUCCESS`, `FAILED` or `CANCELED`. The reason a task cannot start or a pull request was rejected is in `state_cause`.

Read a run's logs in the Dagster UI ([Operations](./Operations#reading-a-run)).

`POST /projects/<id>/tasks` creates a task without a pull request. Its results are delivered like a pull request's, to the project's results repository, under `<target_dir>/api/<task id>/` (`results.zip`, `run.json` and a `spec.json` written from the task's spec as `{"spec": ...}`), on the branch `<target_dir>/api/<task id>`.


## Sensors

The node setting `sensor.<name>` (value `{}`) belongs to a Dagster sensor, and its `enabled` flag turns the sensor on or off. A sensor with no setting runs as the chart says (on by default); Dagster only reads the settings. The interval is a chart value, not a setting. A setting belongs to a setting group, its name before the first dot; an `operate` grant on the group lets a caller switch a setting or change its value, `write` adds or removes settings, `manage` grants. A disabled setting (`enabled: false`) counts as unset for whoever reads it, except a sensor: a disabled sensor setting stops the sensor. Dagster's `settings_sync` sensor applies the settings on its next tick. As a `NodeAdmin` (or the operator):

```sh
# Stop one
curl -sS -X PUT "$FN/global/settings/sensor.task_launcher_sensor" "${AUTH[@]}" -d '{"value": {}, "enabled": false}' | jq

# Back to on
curl -sS -X PUT "$FN/global/settings/sensor.task_launcher_sensor" "${AUTH[@]}" -d '{"value": {}, "enabled": true}' | jq
```

`GET /global/settings` lists every setting; `?group=sensor` lists one group. `POST /global/settings` creates one (`{"name": ..., "value": ..., "enabled": ...}`, 409 if it exists). The groups are under `/global/settings/groups`. nexus-api stores any JSON value under any name and never reads them. See [Operations](./Operations#start-the-sensors).
