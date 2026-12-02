# Architecture Overview

The Federated Node (FN) sends the analysis to the data instead of the data to the analysis. A researcher packages their code as a Docker image and asks for it to run with a pull request. The FN runs it inside the institution's cluster, next to the dataset, and the only thing that leaves is the result files, as a pull request that a person at the institution reviews and merges.

What the FN talks to, and where the data stays:

```mermaid
flowchart LR
    R([Researcher]) -->|opens a task pull request in| TR
    DC([Data controller]) -->|merges task and results pull requests in| GIT
    subgraph GIT["Git provider (GitHub or Gitea)"]
        TR[Trigger repository]
        RR[Results repository]
    end
    subgraph NODE["Federated Node, inside the institution"]
        FN[nexus-api and Dagster]
        TP[Task pod]
        DS[(Dataset)]
    end
    FN -->|polls for merged pull requests| TR
    FN -->|starts| TP
    TP -->|reads| DS
    FN -->|pushes results branch to| RR
    R -->|reads merged results in| RR
```

Nothing calls into the node to start a task: every arrow that crosses the boundary starts from the node. If you only want to install it, start at [Prerequisites](./Prerequisites) and [Deploy: Core](./Deploy-Core). The reasons behind each choice below are indexed in [Design decisions](./Design-Decisions), and what the node does with data and who decides is in [Security and governance](./Security-And-Governance).


## The components

The FN ships as one Helm chart. nexus-api keeps the record and makes every decision, Dagster carries the decisions out, and task pods run in a namespace of their own so the rules there can be strict. Keeping decisions in one place means a sensor that runs late or twice cannot change what is allowed ([Design decisions: tasks and their lifecycle](./Design-Decisions#tasks-and-their-lifecycle)).

Who calls whom inside the node:

```mermaid
flowchart LR
    OP[nexus operator] -->|syncs node config to| API[nexus-api]
    API -->|stores records in| PG[(Postgres)]
    API -->|checks tokens with| KC[Keycloak]
    API -->|keeps credentials in| SEC[fn-secrets namespace]
    API -->|mints repository tokens from| GIT[GitHub or Gitea]
    DG[Dagster] -->|asks and reports to| API
    DG -->|polls and pushes to| GIT
    DG -->|launches| TP[Task pods]
    TP -->|read| DS[(Dataset database)]
```

### What each one does

| Component | Namespace | What it does |
|---|---|---|
| **nexus-api** | release namespace | The FN API (FastAPI, port 5000). It is the record and the rules: projects, datasets, repositories, tasks and results live in its database, and it decides whether a task may run. It also mints short-lived git tokens for the repositories. |
| **Dagster** (webserver, daemon, code server) | release namespace | Runs the sensors that poll git, and the jobs that start task pods and deliver results. A sensor is a check Dagster runs on an interval that starts a job when it finds work. Dagster asks nexus-api what to do and does it. The Dagster UI has no login. |
| **nexus operator** | `fn-operator` | Optional (`operator.enabled`). Turns the node config in the Helm values into records in nexus-api ([Node config](./Node-Config)). |
| **Keycloak** | `keycloak` | Accounts, logins and the five node roles. Reached at `https://<host>/keycloak`. |
| **PostgreSQL** | release namespace | Only if you let the chart run one (development). In production you bring your own server. |
| **Traefik** | release namespace | Optional subchart. Reverse proxy and ingress for nexus-api and Keycloak, using Gateway API routes. |
| **cert-manager** | `fn-certmanager` | Optional subchart. Renews TLS certificates. |
| **Gitea** | release namespace | Optional (`gitea.enabled`). A git host for development, or for a Flux site repository kept inside the cluster. |
| **Task pods** | `tasks` | One per task, created by Dagster. They run the researcher's image. |
| **Secrets** | `fn-secrets` | Holds project secrets: dataset logins and git credentials. Only nexus-api and Dagster can read it. The release namespace holds none. |
| **Quarantine** | `fn-quarantine` | Holds the value of a secret that has been switched off. |

### Read more

- [ADR 0021](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0021-nexus-api-owns-the-record-and-the-rules.md): why nexus-api decides and Dagster only acts, and the alternatives.
- [ADR 0023](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0023-fastapi-replaces-flask.md): why nexus-api is one FastAPI service that owns its deploy and migrations.
- [flows.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/flows.md#components-and-network): the component and network view of a dev cluster.


## How a task runs

A task is one run of an analysis image against a dataset, started by a merged pull request. Asking with a pull request means the request, the person who approved it and the spec are all in git history, and the node never needs an inbound connection ([Design decisions: git and result delivery](./Design-Decisions#git-and-result-delivery)).

The life of a task, from the researcher's pull request to approved results:

```mermaid
sequenceDiagram
    actor R as Researcher
    actor DC as Data controller
    participant G as Git provider
    participant D as Dagster
    participant A as nexus-api
    participant P as Task pod
    R->>G: opens a pull request that adds a task spec
    DC->>G: merges it
    D->>G: polls for merged pull requests
    D->>A: stores the pull request
    A->>A: makes a trigger for each project that watches the repository
    D->>A: sends the spec, which becomes a PENDING task
    D->>A: asks whether the task may launch
    A-->>D: launch, with the run's Secret and ConfigMap
    D->>P: starts the pod
    P->>P: reads the dataset and writes its outputs
    D->>A: reports QUEUED, RUNNING, SUCCESS
    D->>G: pushes a results branch and opens a results pull request
    D->>A: records the result PUSHED, then OPENED
    DC->>G: reviews and merges the results pull request
    D->>A: records the result MERGED
```

### The six steps

1. **Ingest.** A Dagster sensor polls each trigger repository for merged pull requests. nexus-api stores each pull request once, however many projects watch the repository.
2. **Evaluate.** For each project that watches that repository and branch, a pull request that **adds one `.json` file** under the project's watch directory gets a **trigger**, the record of a request to run a task. A pull request that adds no such file is ignored. A trigger with a valid spec becomes a task. One whose pull request adds several files, or whose spec is not valid, is marked `REJECTED` with the reason.
3. **Launch.** Another sensor picks up each pending task. nexus-api checks that everything the task needs is still allowed and unchanged since the task was made, then Dagster starts the pod with the dataset's credentials.
4. **Run.** The pod runs the image. It writes its output to a folder that is all it can see of the shared results volume.
5. **Deliver.** When the run succeeds, Dagster zips the output, pushes it with a copy of the spec and a `run.json` to a branch of the results repository, and opens a pull request.
6. **Review.** Someone at the institution reads the pull request. Merging it releases the results, and the node records the result as merged.

### Example: one pull request, end to end

A researcher on the project `cohort-study` opens a pull request that adds `specs/age-histogram.json` to the trigger repository, and the data controller merges it. On the next poll Dagster stores the pull request, nexus-api makes a trigger for `cohort-study`, and the spec becomes a `PENDING` task. nexus-api confirms the dataset assignment is still active, Dagster starts the pod, and the task ends `SUCCESS`. Dagster pushes `results.zip`, `spec.json` and `run.json` to a new branch and opens a results pull request. The data controller reads the zip, merges, and the result is recorded `MERGED`.

### Task, trigger and result states

Each state lives next to a table of the moves it may make. Writing the state a record already has is always accepted. Any other move not in the table is refused with a 409, the HTTP status for a request that is valid but conflicts with the current state. Dagster does not keep a copy of the tables: it sends the move, and treats a 409 as "already moved on".

The status of a task:

```mermaid
stateDiagram-v2
    [*] --> PENDING
    PENDING --> QUEUED: run queued
    PENDING --> RUNNING: run started
    QUEUED --> RUNNING: run started
    RUNNING --> SUCCESS: run succeeded
    RUNNING --> FAILED: run failed
    RUNNING --> CANCELED: run canceled
    FAILED --> PENDING: retried
    CANCELED --> PENDING: retried
```

A task can also go from `PENDING` or `QUEUED` straight to a finished status (`SUCCESS`, `FAILED` or `CANCELED`), which the diagram leaves out. The finished statuses have no moves. A retry, which needs `FAILED` or `CANCELED`, sets the task back to `PENDING` and counts a new attempt.

The state of a trigger:

```mermaid
stateDiagram-v2
    [*] --> UNKNOWN: pull request stored
    UNKNOWN --> YIELDED: valid spec, task made
    UNKNOWN --> REJECTED: invalid spec or several files
```

The step a result has reached:

```mermaid
stateDiagram-v2
    [*] --> UNKNOWN: result recorded
    UNKNOWN --> PUSHED: branch pushed
    PUSHED --> OPENED: pull request opened
    OPENED --> MERGED: reviewer merged
    OPENED --> CLOSED: reviewer closed
    UNKNOWN --> REVOKED: results assignment revoked
    UNKNOWN --> STALE: task configuration changed
```

A step only moves forward, and may skip a step. `MERGED`, `CLOSED`, `REVOKED` and `STALE` are final. Whether the delivery is under way, done or failed is a separate field, the result's state (`IN_PROGRESS`, `DELIVERED`, `FAILED`), so a failure never moves the step back.

### Starting the sensors

Every Dagster sensor starts **stopped**, and nothing runs until an admin starts them ([Operations](./Operations#start-the-sensors)). A failed task delivers nothing.

### Read more

- [ADR 0001](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0001-polymorphic-triggers.md), [0004](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0004-polymorphic-result-and-forward-only-state.md) and [0005](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0005-state-transition-tables.md): triggers, results and the transition tables, with the alternatives considered.
- [ADR 0013](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0013-results-delivered-as-branch-and-pull-request.md): why results come back as a branch and a pull request.
- [entities.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/entities.md): the schema and every state machine.
- [flows.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/flows.md): the detailed flow of a task, sensor by sensor.
- [nexus-api state rules](https://aridhia-open-source.github.io/PHEMS_federated_node/docs/main/2.x/code-docs/nexus-api-state-rules/): Code docs, generated from the docstrings, of the functions that check a move.
- [Task launcher sensor](https://aridhia-open-source.github.io/PHEMS_federated_node/docs/main/2.x/code-docs/dagster-task-launcher/): Code docs of the sensor that launches pending tasks.
- [Demo walkthrough](./Demo-Walkthrough): the same path on a dev cluster, step by step.


## Global resources and projects

An admin creates the things a node needs once, and then assigns them to projects. Keeping one copy of each repository and dataset means one poll per repository however many projects watch it, and one place to switch it off ([Design decisions: state and records](./Design-Decisions#state-and-records)).

| Global (made once) | What it is |
|---|---|
| **Secret** | A credential: a git App key, a Gitea OAuth app, or a dataset's database login. Stored in Kubernetes. The API never returns the values. |
| **Git provider** | A git host: GitHub or Gitea, with its web and API addresses. |
| **Trigger repository** | The repository whose merged pull requests become tasks. |
| **Results repository** | The repository results are pushed to. |
| **Dataset** | A database the tasks read from and may write results to. |

A **project** is the unit of work. It is assigned one or more datasets and trigger repositories, and one results repository. Each assignment is a **project resource**, the project's own row for that global resource, and holds what is per project: the directory to watch, the branch, where results go. Two projects can watch the same repository, and each gets its own task for a matching pull request.

### Switches

Every resource has an **enabled** flag, which an admin of the resource can flip, and an admin-only **revoked** flag that takes effect at once. Deletes are soft: the record leaves the API but stays in the database. A task is pinned to the configuration it was made with, so a change after it was made stops it rather than running it against something else. [Operations](./Operations#switch-things-on-and-off) says what each switch does.

### Read more

- [ADR 0006](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0006-global-resources-and-project-resources.md): global resources and project resources, and the URL layout.
- [ADR 0008](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0008-enabled-revoked-and-soft-delete.md) and [0009](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0009-task-pinned-to-its-configuration.md): the two flags, soft delete, and task pinning.
- [revoke-and-enabled.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/revoke-and-enabled.md): what each flag does to each resource.


## How the pieces connect

A researcher never talks to the FN to start a task: they talk to git. The FN's own calls go out, not in, so the node needs no inbound route for tasks.

- **Dagster to git.** The sensors and run pods call your git host (`api.github.com` for GitHub) to read merged pull requests and to push and open results.
- **Dagster to nexus-api.** Every decision goes through nexus-api. Dagster signs in with its own `Dagster` account.
- **nexus-api to Keycloak.** nexus-api checks logins and tokens against Keycloak.
- **Task pods to the dataset.** A task pod can reach DNS and the dataset database, and nothing else. It does not talk to nexus-api, Dagster, git or the Kubernetes API.

Admins and researchers who use the API reach it over HTTPS through Traefik. The Dagster UI is never exposed: reach it with a port-forward.

### Read more

- [ADR 0010](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0010-git-api-protocol-and-factory.md) and [0024](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0024-github-app-tokens-minted-by-the-backend.md): one git interface over GitHub and Gitea, and short-lived tokens minted by nexus-api.
- [fednode token stores](https://aridhia-open-source.github.io/PHEMS_federated_node/docs/main/2.x/code-docs/fednode-tokens/): Code docs of where a session keeps its access token.


## Task isolation

A task runs an image that you did not write, next to your data. Four limits keep it to what it was given: its own run's folder, one dataset's login, and no route to the node's own services or the internet ([Design decisions: access and authorization](./Design-Decisions#access-and-authorization)). [Security and governance](./Security-And-Governance) draws what runs inside the node, what crosses out, and where the approval gate is.

| Limit | What it means |
|---|---|
| **Storage** | The pod mounts only its own run's folder on the shared volume, not the volume. Delivery skips symbolic links. |
| **Secrets** | The pod gets one dataset's login in a Secret made for that task, and deleted when it ends. It has no Kubernetes token, and no git credentials. |
| **Namespace** | All tasks run in the `tasks` namespace, apart from nexus-api, Dagster and Keycloak. |
| **Network** | A NetworkPolicy denies all traffic in and out of the namespace, except DNS and the dataset databases you list in `taskNetworkPolicy.datasetEgress`. |

### What the limits depend on

- The network rule only works if your cluster's network plugin enforces NetworkPolicy (Calico, Cilium, or your cloud's add-on). On one that ignores it, the rule does nothing.
- `datasetEgress` is empty by default. A task whose dataset database is not listed there will time out when it connects. [Deploy: Core](./Deploy-Core#let-tasks-reach-their-dataset) shows the value.

None of this limits what a task does with the dataset it was given. What leaves the node is the zip in the results pull request, and a person reads it first.

### Read more

- [ADR 0022](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0022-task-isolation.md): the isolation design, what is built and what is not.
- [Analytics container development](./Analytics-Container-Development): what a task pod is given.


## Access

Every person and program signs in through Keycloak and holds exactly one of five node roles: `SuperUser`, `Administrator`, `Service` (the operator), `Users` and `Dagster`. What a role may do to a given project or dataset is then decided by nexus-api from grants in its own database, so a site can hand sign-in to its own directory without changing who may do what ([Design decisions: access and authorization](./Design-Decisions#access-and-authorization)). Researchers do not need a login for the common case: they work in git.

### Read more

- [Sign-in and roles](./Sign-In-And-Roles) and [Granting access](./Granting-Access): the roles and the per-project grants.
- [ADR 0035](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0035-api-authorization-oidc-authentication.md), [0036](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0036-keycloak-authentication-roles-and-system-accounts.md) and [0037](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0037-cedar-authorization-grants-and-policies.md): sign-in, roles, and grants checked by Cedar policies.


## How deployment works

A site's node is installed and configured from a git repository the site owns. Flux, running in the node's own cluster, pulls that repository and upgrades the release to what it pins, and the nexus operator turns the node config in the values into records in nexus-api. A change is a reviewed merge, and a `git revert` undoes the release and the config together ([Design decisions: node configuration and deployment](./Design-Decisions#node-configuration-and-deployment)).

How a change in the site repository reaches nexus-api:

```mermaid
flowchart LR
    ADM([Site admin]) -->|merges a change to| SR[Site repository]
    FX[Flux] -->|pulls| SR
    FX -->|fetches chart and images from| OCI[ghcr.io]
    FX -->|upgrades| REL[Node release]
    REL -->|renders nodeConfig as| CR[Custom resources]
    OP[nexus operator] -->|watches| CR
    OP -->|creates, updates, soft-deletes records in| API[nexus-api]
```

Flux is optional: `helm upgrade` by hand with the same values does the same, and without the operator a node is set up through the API ([Set up a project](./Set-Up-A-Project)).

### Read more

- [Deploy with Flux](./Deploy-With-Flux) and [Node config](./Node-Config): how to set each up.
- [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md) and [0032](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0032-declarative-node-config-through-an-operator.md): why Flux and an operator, and the alternatives.


## Decisions you need to make

Some choices are the site's, not the chart's. Each is cheap to get right before the first install and harder after.

**Where does the database live?** In production, point the chart at your own PostgreSQL server. The FN needs its own databases on it, not your research data. The chart can create them if you give it an admin login, or you can create the roles yourself.

**Which git host?** GitHub, with a GitHub App you create, or a Gitea you run. Each repository's secret holds app credentials (a GitHub App key, or a Gitea OAuth app), and nexus-api mints a short-lived token from them when Dagster asks. For GitHub the token lasts an hour and covers one repository.

**Where do results go?** The results repository is where result zips are committed, and the default limit is 10 MiB per zip. The zip is pushed to a branch of that repository before anyone has reviewed it, so decide who can read the repository, and remember that anything merged is in git history for good.

**Who reviews?** The merge button on the results pull request is the control. Decide who at the institution has it.

**What is the network around the node?** Outbound HTTPS to `ghcr.io` (images), to your git host, and to wherever the analytics images live. No inbound access is needed for tasks.

**Shared storage.** Task results and Dagster's artifacts need `ReadWriteMany` storage: Azure Files, AWS EFS, NFS, or a local path on a single node. The choice is made at install time and is awkward to change later, because it means recreating the volumes. The per-run folders are not removed after delivery, so size it for every run you keep. [Deploy: Core](./Deploy-Core#shared-storage) has the details.

**Is the database connection encrypted?** Set `db.enforceSSL: true`, with `dagster.postgresql.postgresqlParams.sslmode: require`. It is off by default. Turn it on unless the database is on the same host. Managed services such as Azure require it.

**What do you back up?** nexus-api's database and Keycloak's, which are separate databases on the same server. Restoring only nexus-api's gives you a node that knows its datasets and projects but has lost every login.

**Which account does a dataset use?** A dedicated, read-only database account scoped to exactly the schema you intend to expose, not an application or admin account. Task pods connect to the research database directly, so if it is outside the cluster that path must be open: databases in the private ranges are allowed by default, and any other needs a `taskNetworkPolicy.datasetEgress` rule ([Datasets](./Datasets)).

**Who can reach the node?** In production, one public or VPN-reachable HTTPS endpoint fronted by Traefik. nexus-api and the Keycloak login are both behind it. Outbound, the cluster needs `ghcr.io`, your git host and your analytics image registries. If it has no internet egress, mirror those images into an internal registry. The results pull request is a deliberate data egress path, and a person reviews it.

**How are secrets protected?** The Keycloak admin password is in the `kc-secrets` secret in the `keycloak` namespace, and anyone holding it can act as any user. Store it somewhere sensible, and rotate it (`keycloak.credentialGeneration`, or `keycloak.credentialRotation.enabled`). Kubernetes secrets are base64 encoded, not encrypted, unless you have enabled encryption at rest on etcd or use an external secrets provider. Check which is true for your cluster.

**How will you upgrade?** nexus-api applies its database migrations itself, in an init container, on every deploy. A Helm rollback does not roll the schema back, so take a database snapshot before upgrading. You install the Gateway API and Traefik CRDs, so you also upgrade them ([Prerequisites](./Prerequisites#install-the-gateway-api-and-traefik-crds)).

### Read more

- [Prerequisites](./Prerequisites) and [Deploy: Core](./Deploy-Core) to install it.
- [Security and governance](./Security-And-Governance): what the node does with data, and what it does not do.
