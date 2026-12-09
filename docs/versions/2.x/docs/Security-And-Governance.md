# Security and governance

This page explains what happens to data on a Federated Node (FN) 2.x and who decides each step: where analysis runs, what leaves, who approves it, how access is given and taken away, where credentials live, what is recorded, and what the node does not do. Under each part, a "Where to look in the code" line names the files that make it true, so you can check it yourself.

For how the components fit together, see [Architecture](./Architecture). For why each choice was made, see [Design decisions](./Design-Decisions).


## Where analysis runs and what leaves the node

The researcher's analysis comes to the data, not the other way round: it runs as a container in your cluster, against your database, and the data is never copied out for it. The only output that leaves is a zip of the files the task wrote, pushed to a git repository your institution chooses. It joins that repository's base branch only when a person merges a pull request, so what leaves stays a decision made at your institution.

Which parts run inside the node, what crosses out, and where a person approves it:

```mermaid
flowchart LR
    subgraph node["Inside the node"]
        dagster["Dagster sensors and jobs"]
        api["nexus-api"]
        secrets[("fn-secrets namespace")]
        task["Task pod in the tasks namespace"]
        vol[("Artifacts volume, one folder per run")]
    end
    db[("Dataset database")]
    net(["Public internet"])
    subgraph git["Git host"]
        trig["Trigger repository"]
        branch["Results branch with results.zip"]
        base["Base branch of the results repository"]
    end
    dagster -->|reads merged pull requests from| trig
    dagster -->|asks to launch| api
    api -->|reads dataset login from| secrets
    dagster -->|starts| task
    task -->|queries| db
    task -.->|is denied| net
    task -->|writes output to| vol
    dagster -->|zips and pushes| branch
    branch -->|merges into, once a reviewer approves| base
```

### What runs inside the node

- **nexus-api** holds the record and the rules. Before each launch it decides whether the task may run, from the current state of everything the task uses.
- **Dagster** carries out what nexus-api decides. Its sensors read git, start task pods and deliver results.
- **Task pods** run the researcher's image, one pod per run, in the `tasks` namespace.
- **Credentials** (dataset logins and git credentials) are Kubernetes Secrets in the `fn-secrets` namespace.

Where to look in the code: `nexus/api/app/routers/projects/tasks_api.py` (`launch_task`), `nexus/api/app/models/task.py` (`Task.decide_launch`), `k8s/federated-node/templates/task-namespace.yaml`, `k8s/federated-node/templates/secrets-namespace.yaml`.

### What crosses out

- Dagster reads merged pull requests from each trigger repository on your git host.
- The task pod connects to the dataset database. That database may be inside or outside the cluster.
- Delivery pushes a new branch to the results repository. The branch holds `results.zip` (everything the task wrote to its folder), `spec.json` (the pull request's spec file, byte for byte) and `run.json` (the node id, the project, the trigger pull request and merge commit, the task id, the dataset name, the zip's size and file count, and the delivery time).
- A zip over `fnDagster.results.maxZipBytes` (10 MiB by default) is refused and nothing is pushed.

Where to look in the code: `dagster/app/delivery/results.py` (`ResultsDelivery._push`), `dagster/app/delivery/git_push.py` (`zip_dir`), `k8s/federated-node/values.yaml` (`fnDagster.results.maxZipBytes`).

### When the zip leaves

The push comes before the review. Once Dagster pushes the branch, `results.zip` is on your git host, and anyone who can read the results repository can read it, whether or not the pull request is ever merged. The merge approves the result into the base branch. It does not approve the push. Decide who can read the results repository with that in mind.

Where to look in the code: `dagster/app/delivery/results.py` (`ResultsDelivery`: "Delivery stops at the push"), `dagster/app/definitions/sensors/task/pull_request_sync.py` (opens the pull request after the push).

### Read more

- [ADR 0013, results delivered as a branch and a pull request](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0013-results-delivered-as-branch-and-pull-request.md): the decision and the alternatives considered.
- [ADR 0021, nexus-api owns the record and the rules](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0021-nexus-api-owns-the-record-and-the-rules.md): why nexus-api decides and Dagster carries out.
- [flows.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/flows.md): the flow of a task, sensor by sensor.
- [Architecture](./Architecture): the components and what talks to what.


## Task isolation

A task runs an image your institution did not write, holding a login to your data. The node keeps it to what it was given: its own folder of storage, one dataset login, a namespace with no Kubernetes access, a network that reaches DNS and the database only, and a fixed share of CPU, memory and time. None of this limits what the task does with the dataset it was given. The review of the results pull request is the control for that.

### Network egress

- One NetworkPolicy covers every pod in the tasks namespace (`podSelector: {}`). It denies all ingress, and allows egress only to cluster DNS (UDP and TCP 53), to the private ranges in `taskNetworkPolicy.privateEgress` (`10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16` by default, any port), and to the rules in `taskNetworkPolicy.datasetEgress` (empty by default). A task cannot reach the public internet.
- A `datasetEgress` rule without both `to` and `ports` fails the chart, because it would open every destination or every port. The chart also fails if the tasks namespace is the release namespace or the Keycloak namespace.
- The private ranges include the node's own pods, so those refuse tasks themselves. Postgres, Gitea, the Dagster webserver and code server, and, behind the chart's Traefik, nexus-api, nexus-ui and Keycloak accept ingress from every namespace except the tasks namespace.
- The policy is on by default. `taskNetworkPolicy.enabled: false` turns it off, for a site that manages the tasks namespace itself.
- A NetworkPolicy does nothing on a cluster whose network plugin (CNI) does not enforce it. Check yours.

Where to look in the code: `k8s/federated-node/templates/task-network-policy.yaml`, `k8s/federated-node/templates/internal-ingress-policy.yaml`, `k8s/federated-node/values.yaml` (`taskNetworkPolicy`).

### Resource limits

- A LimitRange in the tasks namespace, `task-compute`, gives a container that asks for nothing requests of 500m CPU and 1Gi memory and limits of 2 CPU and 4Gi, and caps any container at 4 CPU and 16Gi (`taskCompute` in the chart values).
- nexus-api checks a spec's `compute` against the same values when the pull request is evaluated, so a spec that asks for more is rejected instead of failing at launch.
- A pod is killed after `fnDagster.taskPod.activeDeadlineSeconds` (21600 seconds, 6 hours, by default).
- The container runs as non-root, with no privilege escalation, all Linux capabilities dropped and the runtime's default seccomp profile.

Where to look in the code: `k8s/federated-node/templates/task-limit-range.yaml`, `fednode/clients/nexus/models/task_compute.py` (`TaskCompute`), `nexus/api/app/dtos/task_spec.py`, `dagster/app/definitions/pipes.py` (`_build_base_pod_spec`), `dagster/app/settings/groups.py` (`to_container_security_context`).

### Storage and Kubernetes access

- Each run has a folder on the artifacts volume, `<mount>/<run id>`. The task pod mounts only that folder (`subPath`), so it cannot see other runs' output. The delivery run mounts the same folder read-only.
- Delivery skips symbolic links when it zips, refuses an artifacts folder that is a link, and checks that the output path stays inside the clone.
- The pod gets no Kubernetes token (`automountServiceAccountToken: false`). The Role in the tasks namespace is for Dagster's service accounts, and covers pods, pod logs and events only.

Where to look in the code: `dagster/app/definitions/pipes.py` (`_pod_volume_mounts`, `_build_base_pod_spec`), `dagster/app/definitions/sensors/base.py` (`artifacts_volume_tags`), `dagster/app/delivery/git_push.py` (`zip_dir`), `k8s/federated-node/templates/dagster-user-roles.yaml`.

### No cross-project access

- A task's dataset comes from its own project's assignments, and the assignment must be active. A spec that names a dataset the project does not hold is refused.
- The pod receives only that dataset's login, in a Secret made for that run (see [Credentials](#credentials)).
- Every project's tasks share the one tasks namespace, so they share one NetworkPolicy and one LimitRange. A project cannot be given different network rules or limits from another.

Where to look in the code: `nexus/api/app/models/project.py` (`Project.resolve_dataset`), `nexus/api/app/helpers/run_resources.py`, `k8s/federated-node/templates/task-namespace.yaml`.

### Read more

- [ADR 0022, task isolation](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0022-task-isolation.md): the decision for storage, secrets, namespace and network, and the alternatives considered.
- [Task launcher sensor](https://aridhia-open-source.github.io/PHEMS_federated_node/docs/main/2.x/code-docs/dagster_app/definitions/sensors/task/launcher/): the Code docs of the step that launches each pending task.
- [Analytics container development](./Analytics-Container-Development#what-the-pod-is-and-is-not-allowed-to-do): the same limits as a researcher sees them.
- [Deploy: Core](./Deploy-Core#let-tasks-reach-their-dataset): how to list a dataset database in `datasetEgress`.


## The results pull request

Results reach the researcher only as a pull request into your results repository, and a person with merge rights there decides whether to accept it. The node does not read or judge the files. It packages them, records where they went, and tracks the pull request until it is merged or closed, so git holds the history of every result that was accepted.

How a task's result moves, from a finished task to a merged or closed pull request:

```mermaid
stateDiagram-v2
    [*] --> UNKNOWN: task SUCCESS
    [*] --> REVOKED: something it uses is revoked
    [*] --> STALE: configuration changed
    UNKNOWN --> PUSHED: Dagster pushes the branch
    UNKNOWN --> REVOKED: revoked before the push
    PUSHED --> REVOKED: revoked before the pull request opens
    PUSHED --> OPENED: sync sensor opens the pull request
    OPENED --> MERGED: a reviewer merges
    OPENED --> CLOSED: a reviewer closes
```

A result only moves forward. `MERGED`, `CLOSED`, `REVOKED` and `STALE` are final.

### The branch and its pull request

- The branch is `<target_dir>/<trigger repository name>/<pr number>/<task id>-<merge sha[:7]>`. A branch that already exists is from an earlier attempt and is not pushed again.
- `results_pull_request_sync_sensor` opens the pull request into the task's pinned base branch, then records it as `OPENED`, `MERGED` or `CLOSED` as the git host reports it.
- A node that wants push-only delivery stops that sensor. Sensors run from the chart defaults (`fnDagster.sensors.defaults`, on) unless a node setting `sensor.<name>` overrides one, set by a `NodeAdmin` through the API or by the operator from git.

Where to look in the code: `dagster/app/delivery/results.py` (`ResultsDelivery._push`), `dagster/app/definitions/sensors/task/pull_request_sync.py`, `nexus/api/app/models/pull_request_result_step.py` (`PullRequestResultStep`), `k8s/federated-node/values.yaml` (`fnDagster.sensors`), `dagster/app/definitions/sensors/settings_sync.py`.

### Who approves

The node keeps no list of reviewers. Whoever has merge rights on the results repository in your git host approves, and branch protection on that host is how you require more than one. nexus-api has `POST /projects/<id>/tasks/<task_id>/results/approve` and `.../results/block` routes, but both answer `501 Not implemented`.

Where to look in the code: `nexus/api/app/routers/projects/tasks_api.py` (`approve_results`, `block_results`).

### Refused deliveries

Every delivery starts by asking nexus-api for the result (`POST /projects/<pid>/results`), which is the only gate:

- A task that did not succeed gets no result (409), so a failed task delivers nothing.
- If anything the task uses is revoked or deleted, the result is `REVOKED` and nothing is ever pushed.
- If the task's pinned configuration changed after it was created, the result is `STALE` and nothing is pushed.
- If the results repository or its assignment is only switched off, the result is `FAILED` and held, and the retry sensor delivers it once it is back on.

Where to look in the code: `nexus/api/app/routers/projects/results_api.py` (`post_result`), `nexus/api/app/models/task.py` (`Task.revoked_resources`).

### Read more

- [ADR 0013, results delivered as a branch and a pull request](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0013-results-delivered-as-branch-and-pull-request.md): the decision, the layout and the alternatives considered.
- [ADR 0015, run keys, retries and results pull request sync](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0015-run-keys-retries-and-results-pr-sync.md): how delivery is retried and the pull request tracked.
- [results-delivery.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/sensors/results-delivery.md) and [results-pr-sync.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/sensors/results-pr-sync.md): each sensor's steps.
- [Operations](./Operations#results-not-delivered): what to check when results do not appear.


## Granting and revoking datasets

A dataset is registered once on the node and then assigned to each project that may use it, and a task can only run against a dataset its project holds. Access is taken away with flags, never by removing rows, so the record of what produced each past result stays whole. Two separate flags keep a person's temporary switch apart from a controller's withdrawal, so neither overwrites the other.

### Assigning a dataset to a project

- `PUT /projects/<pid>/datasets/<dataset_id>` assigns a dataset. The caller needs `write` on the project and `assign` on the dataset (see [Who can do what](#who-can-do-what)).
- The first dataset assigned becomes the project's default.
- The assignment is a project resource: the project's own row for the dataset, with its own flags.

Where to look in the code: `nexus/api/app/routers/projects/projects_api.py` (`put_project_dataset`).

### Enabled and revoked

- **`enabled`** switches something off for now. It stops new work, and work in flight finishes.
- **`revoked`** withdraws access. It blocks the work and takes effect at once. Setting it never changes `enabled`, so un-revoking restores the state before.
- Both flags are on the project, on each project resource, and on each dataset, trigger repository, results repository and git provider. A secret has `enabled` only.
- Revoking a dataset for every project is `PATCH /global/datasets/<id>`, which needs `write` on the dataset. Revoking it for one project is `PATCH /projects/<pid>/datasets/<dataset_id>`, which needs `write` on the project. Turning an assignment on or off needs only `operate`. A `Users` account can never use `write`, and the `System` (Dagster) account can only read, so neither can revoke.

Where to look in the code: `nexus/api/app/routers/projects/projects_api.py` (`patch_project`, the project dataset `PATCH`), `nexus/api/app/routers/globals/datasets_api.py` (`patch_dataset`), `nexus/api/authz/policies.cedar` (`*.write.users`).

### What a revoke stops

- A waiting task that uses anything revoked or deleted fails at launch, with the cause in `state_cause`.
- A result for such a task is `REVOKED`, final, and never delivered.
- A revoked project gets no new tasks, from a pull request or the API (409).
- nexus-api refuses a git token (403) for a revoked repository or provider, or for a revoked project or assignment.
- A task already running is not stopped: nexus-api has no permission on pods. A push already under way may complete.

Where to look in the code: `nexus/api/app/models/task.py` (`Task.revoked_resources`, `Task.decide_launch`), `nexus/api/app/models/git_repository.py` (`GitRepositoryMixin.require_token_allowed`), `k8s/federated-node/templates/nexus-api-roles.yaml`.

### Soft delete

- `DELETE` sets `deleted_at` and, on every row with the flag, `revoked`, so a deleted record blocks like a revoked one.
- Every query hides deleted rows, so for the API they are gone (404, not listed). References from history, such as a task's project, still load them.
- Deleting a dataset that projects still hold is a 409 naming them, unless `?force=true`, which revokes and deletes each project's assignment too.
- Deleting a project soft deletes all its assignments. Its tasks and triggers stay.
- Names are unique only among rows that are not deleted, so a deleted name is free again.
- The nexus operator, which applies node config from git, deletes through the same routes and never sends `?force=true`, so it cannot take another project's resources with it.

Where to look in the code: `nexus/api/app/database/soft_delete.py` (`SoftDeleteMixin.soft_delete`, `delete_global`), `nexus/api/app/routers/projects/projects_api.py` (`delete_project`), `nexus/api/migrations/versions/001_baseline.py` (partial unique indexes), `nexus/operator/nexus_operator/sync.py` (`delete_dataset`), `fednode/clients/nexus/client.py` (`BackendAPI.delete_dataset`).

### Example: revoking access

A data controller withdraws dataset 12 from project 3 while two of its tasks wait and one runs. An admin with `write` on project 3 sends `PATCH /projects/3/datasets/12` with `{"revoked": true}`, and the flag is set in that request. On the launcher's next pass, nexus-api fails both waiting tasks and names the dataset as the cause. The running task finishes, but when Dagster asks for its result, nexus-api records `REVOKED` and nothing is pushed. Project 3's other datasets, and dataset 12 in other projects, carry on as before.

### Read more

- [ADR 0008, enabled, revoked and soft delete](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0008-enabled-revoked-and-soft-delete.md): the decision, what each flag does to each kind of work, and the alternatives considered.
- [ADR 0026, apply is additive, delete is a soft delete](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0026-apply-is-additive-delete-is-a-soft-delete.md): why config tooling never deletes with `force`.
- [revoke-and-enabled.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/revoke-and-enabled.md): the full tables of states and the launch and delivery flows.
- [nexus-api state rules](https://aridhia-open-source.github.io/PHEMS_federated_node/docs/main/2.x/code-docs/nexus_api/rules/state_rules/): the Code docs of the checks that refuse a move.
- [Operations](./Operations#switch-things-on-and-off): the calls to switch each thing off.


## Credentials

A credential is stored once, as a Kubernetes Secret in its own namespace, and nexus-api's database holds only a reference to it. nexus-api is the only part of the node that reads dataset logins and git credentials, and it hands out narrow copies: one dataset's login per task run, and git tokens that expire and cover one repository. The API never returns a stored value.

### Where credentials live

- A secret's row holds a label, a provider (`K8S`), a key (`fn-secret-<label>`, fixed once made) and a namespace. The value is only in the Kubernetes Secret, in the secrets namespace (`fn-secrets` by default).
- `POST /global/secrets` takes the values and writes them to the store. The secret's API response has no field for values.
- nexus-api may get, create, patch and delete Secrets in the secrets and quarantine namespaces, and in the tasks namespace for run and registry pull secrets. It never lists Secrets.
- The node writes plain Kubernetes Secrets. Whether they are encrypted at rest depends on your cluster's etcd encryption or secrets provider.
- Every change to a secret goes through nexus-api. With GitOps, the operator copies a value from its source Kubernetes Secret into nexus-api and re-reads that source on a timer, so a rotated value is picked up; each nexus-api pod rebuilds a repository's git session when its secret changes ([Node secrets](./Node-Secrets#rotate-a-value)).
- Chart values name Secrets, never hold their values: for example `firstUserSecret` and `superuserSecret` give a Secret's name and keys.

Where to look in the code: `nexus/api/app/models/secret.py` (`KEY_PREFIX`), `nexus/api/app/dtos/secret.py` (`SecretDTO`), `fednode/clients/kubernetes/secret_store.py` (`K8sSecretProvider`), `k8s/federated-node/templates/secrets-namespace.yaml`, `k8s/federated-node/templates/nexus-api-roles.yaml`, `k8s/federated-node/values.yaml`.

### Switching a credential off

- Disabling a secret moves its value to the quarantine namespace (`fn-quarantine`) and disables the datasets and repositories that use it, in the same request. Enabling it moves the value back, but leaves them off.
- Deleting a secret deletes its value from both namespaces. It is a 409 while an enabled dataset or repository uses it, unless `?force=true`.

Where to look in the code: `nexus/api/app/routers/globals/secrets_api.py` (`patch_secret`, the `DELETE` route), `fednode/clients/kubernetes/secret_store.py` (`K8sSecretProvider.quarantine`, `restore`), `k8s/federated-node/templates/quarantine-namespace.yaml`.

### Dataset logins in a task

- When a run starts, nexus-api reads the dataset's login itself and creates a Secret for that run, `task-<task_id>-<run_id>`, in the tasks namespace, holding only `USERNAME` and `PASSWORD`. The credentials never pass through Dagster.
- The pod reads them as `DB_USERNAME` and `DB_PASSWORD` through `secretKeyRef`, and `CONNECTION_STRING` refers to them as `$(DB_USERNAME)` and `$(DB_PASSWORD)`, so the password is not written into the pod spec.
- When the task reaches `SUCCESS`, `FAILED` or `CANCELED`, nexus-api deletes the run's Secret and ConfigMap by their `fn/run_id` label.

Where to look in the code: `nexus/api/app/helpers/run_resources.py`, `dagster/app/definitions/pipes.py` (`_pod_env`).

### Short-lived git tokens

- A trigger or results repository's secret holds a long-lived credential: a GitHub App (`APP_ID`, `INSTALLATION_ID`, `PRIVATE_KEY`), a Gitea OAuth2 app (`CLIENT_ID`, `CLIENT_SECRET`, `REFRESH_TOKEN`), or a static `TOKEN`.
- Dagster asks nexus-api for a token at the moment it needs one (`POST /global/repositories/triggers/<id>/token` or `.../results/<id>/token`). Only the `System` (Dagster) account may call these routes.
- For GitHub, nexus-api exchanges the App key for an installation token restricted to that one repository, with read access for a trigger repository and write access for a results repository. For Gitea, it exchanges the refresh token and saves the new one.
- The token is cached in the repository's own Secret and reused until it is within 5 minutes of expiring. A static `TOKEN` has no expiry.
- nexus-api refuses a token (403) when the repository, its provider or its secret is disabled or revoked, or the project or its assignment is revoked. A token already handed out stays valid until it expires.

Where to look in the code: `nexus/api/app/helpers/git.py` (`repository_session`, `repository_token`), `fednode/clients/git/github.py`, `fednode/clients/git/gitea.py`, `fednode/clients/git/provider.py` (`reuse_margin`), `nexus/api/app/routers/globals/results_repositories_api.py` (`post_token`), `nexus/api/app/models/git_repository.py` (`require_token_allowed`).

### Keeping credentials out of commands and logs

- The git push sends the token in an `http.extraHeader` set through the environment, never in the remote URL or the command line, so it cannot appear in a git error.
- A repository's connection check returns nothing that includes the token.
- The dataset password reaches the pod by reference, not as a literal in its spec.

Where to look in the code: `dagster/app/delivery/git_push.py` (`auth_env`), `nexus/api/app/models/git_repository.py` (`prepare_connection_check`), `dagster/app/definitions/pipes.py` (`_secret_env`).

### Read more

- [ADR 0007, secrets and secret providers](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0007-secrets-and-secret-providers.md): why the database holds a reference and the store holds the value, and the alternatives considered.
- [ADR 0024, short-lived git tokens minted by the backend](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0024-github-app-tokens-minted-by-the-backend.md): the decision for GitHub App and Gitea OAuth2 tokens, and the alternatives considered.
- [revoke-and-enabled.md, Secrets](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/revoke-and-enabled.md#secrets): what disabling, rotating and deleting a secret does.
- [fednode token stores](https://aridhia-open-source.github.io/PHEMS_federated_node/docs/main/2.x/code-docs/fednode/tokens/): the Code docs of where a session keeps its token.
- [Node secrets](./Node-Secrets): naming, placing and rotating the node's own Secrets.


## Who can do what

Keycloak says who someone is: their user id, their one node role and their groups. nexus-api decides what they may do, record by record, from grants in its own database and a policy file in the repository. A change of access is then one row written with the record, and a change of the rules is one reviewed pull request.

How nexus-api decides a request:

```mermaid
flowchart TD
    req["Request with a bearer token"] -->|verifies signature, issuer and client| role{"Exactly one node role?"}
    role -->|no: refuses| r401["401"]
    role -->|yes: loads the record through| access["Access check on the route"]
    access -->|looks up| grants[("Caller's unexpired grants on the record")]
    access -->|asks| cedar{"Cedar policies allow it?"}
    grants -->|feed| cedar
    cedar -->|yes: hands the record to| route["The route runs"]
    cedar -->|no: refuses with| r409["409 naming the record"]
```

### Sign-in and the six roles

- nexus-api checks each access token itself, against the realm's published keys: the signature (RS256), the issuer, and that the token was issued to an allowed client. A normal request makes no call to Keycloak.
- A token must carry exactly one node role, or it is a 401. Keycloak's own roles are ignored.
- Each role is a Keycloak group under `/roles/`, so a site can feed role membership from its own directory.

| Role | Group | What it holds |
|---|---|---|
| `SuperUser` | `/roles/superuser` | Any action on any record that no `forbid` rule stops. The break-glass account, created on install when `superuserSecret` is set |
| `Administrator` | `/roles/admins` | Read every project, global record and setting; create global records and projects; assign any global record to a project; enrol users |
| `NodeAdmin` | `/roles/nodeadmin` | Everything an `Administrator` has, plus manage on every project and global record, and on the node settings. The first user |
| `Operator` | `/roles/operator` | Create global records and projects, and read and change node settings. The nexus operator's account |
| `Users` | `/roles/users` | Nothing beyond their grants |
| `System` | `/roles/system` | Read every record, and the pipeline routes only it may call. The Dagster account |

An `Administrator` can create and assign any global record, but changing, revoking or granting on one needs a grant on it: it holds `manage` on the records it created. A `NodeAdmin` needs no grant.

The operator and Dagster sign in as Keycloak users in their role groups, with passwords kept in Kubernetes Secrets.

Where to look in the code: `nexus/api/app/helpers/wrappers.py` (`get_caller`, `system_only`), `fednode/clients/keycloak/keys.py` (`AccessTokenVerifier.claims`), `nexus/api/app/dtos/caller.py` (`Caller.from_claims`), `nexus/api/app/models/node_role.py` (`NodeRole`), `nexus/api/authz/roles.yaml`, `build/kc-init/realm.py`.

### Grants

- A grant gives one user or one Keycloak group one relation on one project or global record, optionally until a date (`expires_at`). The relations are `read`, `assign`, `execute`, `operate`, `write` and `manage`.
- Whoever creates a project or global record gets `manage` on it, in the same transaction. A record the operator creates gives `manage` to the group `/roles/operator` instead.
- Only a `manage` holder, a `NodeAdmin` or the `SuperUser` may add or remove a record's grants. To hand a record to a new owner, give them `manage` and remove the old owner's grant.
- A project's secrets, repositories and assignments have no grants of their own. Every check on them is a check on the project.

Where to look in the code: `nexus/api/app/models/grant.py` (`Grant`), `nexus/api/app/rules/ownership.py` (`set_creator`, `add_manage`), `nexus/api/app/routers/grants_api.py`.

### The Cedar policies

- The rules are one file, `nexus/api/authz/policies.cedar`. Nothing is allowed unless a `permit` matches, and a `forbid` always wins.
- Two `forbid` rules apply to everyone: a `Users` account can never use `write` or `manage`, even if granted them, and nobody runs tasks on a revoked dataset, `SuperUser` included.
- At startup nexus-api validates the policies against their schema, requires every rule to have an `@id`, and checks that `roles.yaml` lists exactly the six node roles. It refuses to start if any route has no `Access` check, or if a route marked unchecked has no role gate of its own.
- A refused request is a 409 naming the record, so the caller knows what to ask for. Lists show only the rows the caller may read.

Where to look in the code: `nexus/api/authz/policies.cedar`, `nexus/api/app/rules/authz.py` (`decide`, `check_policies`, `Access`, `Listing`, `routes_without_access`), `nexus/api/app/__init__.py` (`create_app`).

### Tasks from pull requests

A task requested through the API needs `execute` on the project. A task from a merged pull request is created by the Dagster account and is not checked against any person's grant: the gate there is who may merge into the trigger repository's watched branch.

Where to look in the code: `nexus/api/app/routers/projects/tasks_api.py` (`post_tasks`), `nexus/api/app/routers/projects/project_trigger_repositories_api.py` (`post_task`), `nexus/api/app/rules/authz.py` (`SYSTEM_ONLY`).

### Read more

- [ADR 0035, OIDC authentication and API authorization](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0035-api-authorization-oidc-authentication.md): why the provider authenticates and nexus-api authorizes, and the alternatives considered.
- [ADR 0036, roles and accounts](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0036-keycloak-authentication-roles-and-system-accounts.md): the six roles, the role groups and the system accounts.
- [ADR 0037, Cedar grants and policies](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0037-cedar-authorization-grants-and-policies.md): the grants table, the relations, the check and the alternatives considered.
- [Sign-in and roles](./Sign-In-And-Roles) and [Granting access](./Granting-Access): the calls an admin makes.


## What is audited

The node records who created each project and global record, who made each grant, which policy files it ran with, and the full history of tasks, triggers and results. It keeps no log of API calls: there is no audit table and no route for one. What is recorded is spread across nexus-api's database, the pod logs, Dagster and git.

### In nexus-api's database

- Every project and global record has `created_by`, set once. It is in the record's API response.
- Every grant has `created_by`, `created_at` and its `expires_at`. `GET <record path>/grants` lists them.
- The `users` table has one row per account that has called nexus-api, with its username and `last_seen_at` (updated at most once a minute).
- `policy_versions` keeps the hash and contents of the policy files, one row for each new hash, written at startup. No route reads it.
- Deleted rows stay, so tasks, triggers and results keep their references. No route reads a deleted row.
- Tasks keep a `state_cause`, and results an `error` and `attempts`.

Where to look in the code: `nexus/api/app/models/user.py` (`CreatedByMixin`, `User`), `nexus/api/app/models/grant.py`, `nexus/api/app/models/policy_version.py`, `nexus/api/app/rules/authz.py` (`record_policy_version`), `nexus/api/app/database/soft_delete.py`.

### In the logs

- nexus-api's `authz` logger writes a line for each access decision, naming the rules that decided it, at INFO level. nexus-api sets its root log level to WARNING and gives `authz` no level of its own, so as shipped these lines are dropped. Only a row dropped from a list ("Read of ... refused to ...") reaches the pod log, at WARNING.
- `GET /projects/<id>/tasks/<task_id>/logs` answers `501 Not implemented`. A run's logs are in the Dagster UI, which the chart gives no route: reach it by port-forward.

Where to look in the code: `nexus/api/app/rules/authz.py` (`is_allowed`, `Listing.allowed`), `nexus/api/app/__init__.py` (`logging.basicConfig`), `nexus/api/app/routers/projects/tasks_api.py` (`get_tasks_logs`), `k8s/federated-node/templates/` (HTTPRoutes for nexus-api, nexus-ui and Keycloak only).

### In git

Each delivered result is a branch with its `run.json`, and each merge or close is in the results repository's history. The trigger pull requests stay in the trigger repository.

Where to look in the code: `dagster/app/delivery/results.py` (`RunRecord`).

### Read more

- [ADR 0037, Cedar grants and policies](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0037-cedar-authorization-grants-and-policies.md): `created_by`, `policy_versions` and the decision log.
- [ADR 0008, enabled, revoked and soft delete](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0008-enabled-revoked-and-soft-delete.md): why deleted rows are kept.
- [ADR 0023, FastAPI replaces Flask](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0023-fastapi-replaces-flask.md): audit is listed among its open questions.
- [Operations](./Operations#checking-on-it): where to look on a running node.


## What the node does not do

Some controls a data controller might expect are not built on this line, and a few built ones have limits. They are listed here so that nobody assumes them. Each is something the code confirms today.

### No audit log

There is no audit table, no audit route, and the access decision log is dropped at the default log level (see [What is audited](#what-is-audited)). Whether the node should own an audit log is an open question.

Where to look in the code: `nexus/api/app/models/` (no audit model), `nexus/api/app/__init__.py` (`logging.basicConfig`).

### No data access requests

There is no data access request (DAR) model, table or route. `TODO(DAR)` markers show where the checks used to be. The nearest thing today is an `execute` grant with an `expires_at`, made by hand, and that only governs tasks requested through the API.

Where to look in the code: `nexus/api/app/models/task.py` (`TODO(DAR)`), `nexus/api/app/routers/globals/datasets_api.py` (`TODO(DAR)`).

### No image allow-list

Any image reference with a tag or a digest is accepted. The node does not check the registry, the image or who built it.

Where to look in the code: `nexus/api/app/models/task.py` (`Task.validate_image_format`).

### No check of what results contain

The node does not inspect `results.zip`. The only limit is its size. The approve and block routes answer 501, and the review is whatever your reviewers do before they merge.

Where to look in the code: `dagster/app/delivery/results.py`, `nexus/api/app/routers/projects/tasks_api.py` (`approve_results`, `block_results`).

### No hold before the push

The branch with `results.zip` is pushed before anyone reviews it. Anyone who can read the results repository can read it from then on.

Where to look in the code: `dagster/app/delivery/results.py` (`ResultsDelivery._push`).

### No stop for running work

A revoke does not stop a running task, and a push already under way may complete. A git token already handed out stays valid until it expires. A leaked token must also be revoked at the git host.

Where to look in the code: `k8s/federated-node/templates/nexus-api-roles.yaml` (no pod permissions), `nexus/api/app/models/git_repository.py` (`require_token_allowed`).

### No per-project isolation inside the tasks namespace

All projects share one tasks namespace, one NetworkPolicy and one LimitRange. There is no ResourceQuota, so the total CPU and memory of all tasks together is not capped. DNS lookups through cluster DNS are allowed, so DNS remains a possible low-bandwidth channel out. The network rules do nothing on a CNI that does not enforce NetworkPolicy.

Where to look in the code: `k8s/federated-node/templates/task-namespace.yaml`, `k8s/federated-node/templates/task-network-policy.yaml`, `k8s/federated-node/templates/task-limit-range.yaml`.

### No grant check on tasks from pull requests

A merged pull request starts a task without checking any person's grant. Control who can merge into each trigger repository's watched branch.

Where to look in the code: `nexus/api/app/routers/projects/project_trigger_repositories_api.py` (`post_task`).

### No encryption or log filter of its own for credentials

The node stores credentials as plain Kubernetes Secrets and relies on the cluster for encryption at rest. No log filter scrubs credentials: keeping them out of logs relies on the code paths in [Credentials](#credentials) not printing them.

Where to look in the code: `fednode/clients/kubernetes/secret_store.py` (`K8sSecretProvider.set`).

### Access wider than it needs

Dagster's service accounts still hold `get` on Secrets in the secrets namespace, although no Dagster code reads a Secret.

Where to look in the code: `k8s/federated-node/templates/dagster-user-roles.yaml`.

### Run folders are kept

Per-run folders on the artifacts volume are not removed after delivery, so every task's output stays on the volume until someone removes it.

Where to look in the code: `dagster/app/delivery/results.py`, `dagster/app/definitions/sensors/base.py` (`artifacts_volume_tags`: the delivery run mounts the folder read-only).

### Read more

- [ADR 0017, authorization detached from DAR, Keycloak and whitelisted images](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0017-authorization-detached-from-dar-and-keycloak.md): why DAR and image allow-lists were set aside.
- [ADR 0023, FastAPI replaces Flask](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0023-fastapi-replaces-flask.md): the open questions on registries, whitelisted images, DAR and audit.
- [ADR 0022, task isolation](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0022-task-isolation.md): the open questions on namespaces, CNIs and clean-up.
- [Design decisions](./Design-Decisions): every decision on one page.
