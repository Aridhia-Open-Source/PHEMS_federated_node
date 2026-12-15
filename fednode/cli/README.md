# fncli

Dev tooling for the Federated Node: a click CLI that works with a dev node (Gitea, nexus-api
project and the trigger repository the git sensor builds on): it makes the Gitea repositories and credentials the node config needs, triggers tasks with a trigger file, and checks the result. The node's config itself is Kubernetes resources applied with `kubectl` (ADR 0032). New commands go in
`cmds/` and are registered in `cli.py`.

## Requirements

- Python 3.12 or newer
- A working kubeconfig pointing at the dev cluster (the commands read secrets from it)
- For the gitea, trigger and demo commands: the Tilt port-forwards running, so nexus-api
  (`localhost:5000`) and Gitea (`localhost:4000`) are reachable

## Install

fncli is installed by `mise run setup`, from the repo root. It goes editable into `.venv` at the repo root, so changes to `fednode/cli` take effect straight away. With [mise activated in your shell](https://mise.jdx.dev/getting-started.html#activate-mise), `fncli` is on your `PATH` anywhere in the repo. Without activation, `mise exec -- fncli` works.

```bash
mise run setup
fncli hello-world
```

It should print `Hello, world!`. If the shell says `fncli: command not found`, mise is not activated in it, or you are outside the repo.

The install belongs to that checkout, so a worktree needs its own `mise run setup`. If you installed fncli with pipx before, remove that copy so it does not answer instead: `pipx uninstall phems`.

## Usage

Run commands from anywhere inside the repo: `.dev.env` is found by searching up from the current directory. `fncli --help` lists the commands. fncli reads secrets from the CURRENT kubectl context, which must be `kind-fn`.

### Quick start

Three kinds of file, none with a secret value:

- **The context** (`bootstrap/context.yaml`, from `bootstrap/examples/context.yaml`): which node fncli works on (its url, the kubectl context it must be on, its env file) and the `defaults` of the commands. Every command that talks to the node reads it. It is found from the current directory up, or give `--context FILE` (`FNCLI_CONTEXT`). Without one the command stops and tells you to copy the example.
- **Node config** (`config/*.yaml`, `config/*/*.yaml`): Kubernetes custom resources (`fn.aridhia.com/v1alpha1`: GitProvider, NodeSecret, Repository, Dataset, Project) for the dev flows: `gitea.yaml`, `repositories.yaml`, `github/`, `projects/` and `e2e/`. They are applied with `kubectl apply -f`, and the nexus operator syncs them to nexus-api; `kubectl get fn -n fn-operator` shows each resource's Synced and Message. A NodeSecret names a Kubernetes Secret, never a value. [ADR 0032](../../project/decisions/0032-declarative-node-config-through-an-operator.md) has the format and examples.
- **Trigger files** (`triggers/*.json`, examples in `projects/demo/examples/specs/`; a local path or an http(s) URL of a raw file, always given): the JSON that asks the node to run a task, `{"spec": {"image": "...", "env": {...}}}`, the same file whether it is sent in a pull request or (later) to the API.

```bash
cp bootstrap/examples/context.yaml bootstrap/context.yaml
fncli project deploy                     # the demo database, which the dev project's stand-in dataset reads
fncli gitea setup -f config/gitea.yaml -f config/e2e/fn-dev.yaml # the Gitea repos of the dev project, and the Secrets with their OAuth apps
kubectl apply -f config/gitea.yaml -f config/e2e/dev-dataset.yaml -f config/e2e/fn-dev.yaml   # provider, dataset, secrets, repos, project
kubectl get fn -n fn-operator                        # each resource's Synced and Message
fncli start-sensor --group all      # ingest -> evaluate -> launcher, plus the run-status sensors (fncli sensor-status to watch)
fncli trigger projects/demo/examples/specs/demo.json --project fn-dev --pr --merge   # a task, by a merged pull request
kubectl delete -f config/e2e/fn-dev.yaml -f config/e2e/dev-dataset.yaml   # delete it all again, last (Gitea repos stay)
fncli project run PROJECT SPEC [--guided] [--from N]   # on an applied node: the pull request walk, straight through or one confirmed step at a time (see Demo)
```

- `gitea setup -f FILE [-f FILE ...] [--rotate NODESECRET]`: for the Repository resources of the files that are on a Gitea provider (a GitProvider of `type: gitea`, in the files or on the cluster), creates the repository in Gitea under the node's Gitea admin user, and for each NodeSecret they name, a Gitea OAuth app named after the NodeSecret, authorized, with `CLIENT_ID`, `CLIENT_SECRET` and `REFRESH_TOKEN` written into the Kubernetes Secret the NodeSecret's `fromSecret` names. A Secret that exists is kept; `--rotate NODESECRET` authorizes the app again, which rotates its client secret, and rewrites the Secret. Run it before `kubectl apply` of the same file. Secrets that do not come from Gitea (a GitHub App's, a dataset login) are made with `kubectl create secret`, or by the projects chart. Dev only: production Secrets come from SOPS or External Secrets.
- `trigger FILE [--project P] [--pr | --api] [--merge] [--watch] [--timeout N]`: asks the node to run a task with a trigger file. With `--pr`, it adds the file in a new branch and a PR under the watch directory of the project's trigger repository (taken from the project's record in the node, not from the env), and with `--merge` merges the PR, which is what the sensor picks up; with `--watch` it then follows the PR, its task and its run. `--api` is reserved for sending the same file to the task API and says it is not built yet. The project and the way default to the context's `defaults` (`project`, `trigger_type`), `FNCLI_DEFAULT_PROJECT` and `FNCLI_DEFAULT_TRIGGER_TYPE` in the env win over those, and a flag wins over both. When a default is used, the first line of the output says which: `Using the defaults of bootstrap/context.yaml: project demo-gitea, via pr`. So with the defaults set, `fncli trigger projects/demo/examples/specs/demo.json --merge --watch` is enough.
- `open-pr --trigger FILE [--kind watched|unwatched|invalid|failing] [--merge]`: the end-to-end checks' version of the same, on `--project` (else the context's default) and able to open the kinds of pull request the sensor must ignore or reject (see the pull request commands). Use `trigger` for your own work.

Each command that talks to the node first checks that kubectl points at the context's `node.kube_context`, because it reads cluster secrets from the current one. The context's `node.env_file` is loaded first (found from the context file's directory up, like `.dev.env`). A Gitea repository in a file must be under the context's `node.gitea_admin_user`.

Secrets, datasets and the trigger and results repositories are global: they belong to no project. A project is two repos (the trigger repo the sensor watches, and the results repo task results go to), a dataset, and a secret for each; the Project resource only holds assignments of the global ones. Every step is idempotent and can be re-run after a failure.

### Step commands, by entity

**Project** (`cmds/node_project.py`)

| Command | What it does |
|---|---|
| `project-healthcheck` | Prints nexus-api's healthcheck for the project as JSON (can the repos be reached with their tokens?). Exits 1 unless the status is `ok` |

**Secret** (`cmds/secret.py`)

| Command | What it does |
|---|---|
| `verify-git-secret [--entity]` | Asks nexus-api for a token for the repo (`POST /global/repositories/{triggers,results}/{id}/token`, so the repo must be registered) and checks the provider accepts it |

**Pull request** (`cmds/pr.py`; the file name, branch and title carry a timestamp, so it can be re-run)

| Command | What it does |
|---|---|
| `create-gitea-branch [--branch]` | Branches off the repo's default branch |
| `commit-gitea-file --branch --trigger FILE [--kind]` | Commits one new file to the branch: the trigger file, changed by the kind |
| `create-gitea-pr --branch [--kind]` | Opens the PR into the default branch |
| `merge-gitea-pr --number` | Merges the PR; the sensor only picks up merged PRs |
| `merge-results-pr --number` | Merges a results PR in the results repo; the sync sensor then records it as MERGED |

`--kind` picks the file, and so what the sensor makes of the PR: `watched` (default) is the trigger file as a new
`.json` spec file under the watch_dir, which becomes a task; `unwatched` is a file
outside the watch_dir, so the PR creates no trigger; `invalid` is the trigger file under the watch_dir
with an unknown field added to its spec, so the PR is rejected; `failing` adds `DEMO_FORCE_EXIT_CODE=1` to its env, so the task fails.
`fncli trigger` runs the same steps for a project, always `watched`.

**Sensors** (`cmds/sensor.py`; needs the Dagster webserver on `DAGSTER_URL`, default `http://localhost:3000`)

| Command | What it does |
|---|---|
| `start-sensor (--group G \| --name N)` | Starts Dagster sensors: sets `enabled` true on the node's Setting resource for `sensor.<name>` (made when missing; refused for one Flux manages) and waits (up to 120s) until the `settings_sync` sensor has started them. Give one of the two. `--group` is `ingest` (`git_pull_request_ingest_sensor`), `evaluate` (`git_pull_request_evaluate_sensor`), `launcher` (`task_launcher_sensor`), `status` (the five run-status sensors and `task_reconcile_sensor`), `delivery` (`task_results_delivery_sensor`, `results_pull_request_sync_sensor`, `results_delivery_retry_sensor`) or `all` (the twelve). `--name` is one sensor by its Dagster name, e.g. `task_reconcile_sensor` |
| `stop-sensor (--group G \| --name N)` | Stops them, the same choices; a group stops in reverse order, so `all` stops the launcher first |
| `sensor-status` | Prints every sensor's status and last 3 ticks (status, skip reason or error) |

Every sensor runs unless its node setting turns it off. The whole path from a merged PR is: `ingest` polls the repository once and stores the PR, which nexus-api fans out to every project assigned to the repository (a trigger per assignment, UNKNOWN), `evaluate` turns each into a task (YIELDED, or REJECTED with a cause), `launcher`
starts a Dagster run for each PENDING task, and the run-status sensors copy the run's status onto the
task. The reconcile sensor sets every unfinished task to the current status of its run on each tick,
so the start order of the sensors does not matter. `start-sensor --group all` starts them all.

`hello-world` prints a greeting, to check the CLI is installed.

`verify-git-secret` and `delete-gitea-token` take `--project NAME` (else the context's `defaults.project`). The repo and its secret label come from nexus-api project's own trigger or results repository record: the repo is the last uri segment (its `repo_path` is `owner/name`), which must sit under the Gitea admin user (otherwise the command fails), and the secret is the record's. The command fails with a clear message if the project is missing or does not have exactly one record of that kind.

`--entity` is `trigger` (default) or `results`.

Every command that works on a project (`open-pr`, the PR steps, `verify-*`, `project-*`, `resource-set`, `global-set`, `secret-set`, `verify-git-secret`, ...) takes `--context FILE` and `--project NAME`. The context file says how to reach the node (`node.url`, `node.keycloak_namespace`, `node.gitea_admin_user`, `node.kube_context`) and, as `defaults.project` (or `FNCLI_DEFAULT_PROJECT`), which project to use when `--project` is not given; the first line says when it is used, and a command with neither fails. The project's repositories, branches, directories and datasets are read from the node, so there are no `TEST_*`, `NEXUS_API_URL`, `KEYCLOAK_NAMESPACE`, `GITEA_*` or `DEFAULT_PROJECT_DATASET` variables: `.dev.env` holds only the deploy settings, the first Keycloak user, the optional GitHub ids and, optionally, fncli's login.

fncli logs in to nexus-api as, in this order: the `--username` / `--password` options (`fncli --username U --password P COMMAND`), `FN_USERNAME` / `FN_PASSWORD` (from `.dev.env` or the shell), or the login `fncli login --username U --password P` saved in the context file (it signs in once to check it first). With none of them it stops with an error naming the three ways: it never asks. `fncli user add EMAIL [--role administrator]` adds a node user and prints the username and temporary password. It never picks a user itself. Revoking (`--revoked`) needs an Administrator; `verify-git-secret`, `merge-results-pr` and `demo` mint repository git tokens, which only the System user may do: `FN_USERNAME=dagster` with the password from `kubectl get secret dagster-keycloak-creds -n keycloak -o jsonpath='{.data.DAGSTER_KC_PASSWORD}' | base64 -d`. What a task is asked to run is never in the env: it is the trigger file.

## State and rules (for the end-to-end suites)

The suites in [tests/e2e](../tests/e2e/README.md) use these to look at the test project and to change the state nexus-api's rules act on.
Every write prints the HTTP status and body; `--expect STATUS` asserts the status (exit 1 if it differs), which is how the suites
check the 409 rules. `KIND` is `trigger`, `results`, `dataset` or `secret`; `--project NAME` picks another project.

| Command | What it does |
|---|---|
| `project-show [--project]` | JSON of the project's resources (enabled, revoked, active), their pull requests (state, task), tasks and results. Read-only; stdout is clean JSON, so it pipes into `jq` |
| `project-set [--enabled true\|false] [--revoked true\|false] [--backfill]` | Enables or disables the project, or revokes or restores it (admin only) (`PATCH /projects/<id>`). A new project is disabled; enabling it skips the pull requests stored while it was off, unless `--backfill` (with `--enabled true`, on a disabled project) creates their triggers. On a project the operator manages, change its `Project` instead (ADR 0032) |
| `resource-set KIND --enabled/--revoked true\|false [--target-dir DIR] [--base-branch BRANCH]` | Sets the flags of the project's resource for a global resource. `--revoked` is admin only and immediate. `--target-dir` is for the results resource, `--base-branch` for the trigger or results resource. On a project the operator manages, change its `Project` instead (ADR 0032) |
| `global-set KIND [--enabled true\|false] [--revoked true\|false]` | Turns the global resource behind the project's resource on or off; `--revoked` (admin only, trigger and results) withdraws it from every project |
| `secret-set [--entity trigger\|results\|dataset] --enabled true\|false` | Turns a secret on or off. Off also disables the repositories and datasets that use it, and they stay off when it is turned on |

A second project on the same global resources is `kubectl apply -f config/e2e/qa-two.yaml` (the project `qa-two`), and `kubectl delete -f config/e2e/qa-two.yaml` removes it. `config/e2e/qa-three.yaml` is a third.

## Demo

`fncli project run PROJECT SPEC [--guided]` walks the pull request process on a node that `kubectl apply` has already set up with the project's node config, and proves it works: checks that the node can log in to the dataset's database and the git host, a merged pull request that adds the trigger file, its task and its results pull request, then checks of the whole project. It creates and deletes nothing. The flow is `fncli gitea setup -f config/gitea.yaml -f config/repositories.yaml`, `kubectl apply -f config/` and `kubectl kustomize projects/demo/config | flux envsubst | kubectl apply -f -`, then `fncli project run demo-gitea projects/demo/examples/specs/demo.json` (as often as you like), then `kubectl kustomize projects/demo/config | flux envsubst | kubectl delete -f -`. First it reads the project's Project resource and stops with exit 1, showing the operator's message, unless the resource is synced. Without `--guided` every step runs straight through. With `--guided`, before each step it says what the step does, shows the equivalent fncli command and asks: Enter runs it, `s` skips it, `q` quits. Steps are separated by a line of dashes. After each step it lists nexus-api calls it made (`METHOD /path -> status`, repeats counted) and shows what the step made: links to open in the browser (`Open:` lines) and nexus-api objects as JSON. A step that changes the project waits for the change to show in the project's state, polling every second, and prints it when it changes.

```bash
fncli gitea setup -f config/gitea.yaml -f config/repositories.yaml                # first: the Gitea repos and OAuth Secrets
kubectl apply -f config/                             # then the node config (config/gitea.yaml and config/repositories.yaml)
kubectl kustomize projects/demo/config | flux envsubst | kubectl apply -f -   # and the demo project
kubectl get fn -n fn-operator                                 # wait for every row to be synced
fncli project run demo-gitea projects/demo/examples/specs/demo.json --guided             # step by step
fncli project run demo-github projects/demo/examples/specs/demo.json                      # every step straight through, on GitHub (phems-sandbox; apply config/github/demo-github.yaml first)
fncli project run demo-gitea projects/demo/examples/specs/demo-failing.json   # a task that fails
fncli project run demo-gitea projects/demo/examples/specs/demo.json --from 5             # start at step 5, e.g. after a step failed
kubectl kustomize projects/demo/config | flux envsubst | kubectl delete -f -                   # last: clean up
```

It needs the dev cluster with Tilt running and the Dagster sensors already running, and the demo database (`fncli project deploy`, `seed demo` and `setup demo`). The demo's names are the Project resource's: the project from `--project`, else the context's `defaults.project` (the first line says), with that project's first trigger repository, results repository and dataset, so it never touches the e2e project. The repositories' hosts and providers are read from the node. It can be rerun. The pull request step is `fncli trigger --pr --merge --watch` with the trigger file.

On GitHub the repo must already exist, and its NodeSecret reads a Kubernetes Secret with the App's `APP_ID`, `INSTALLATION_ID` and `PRIVATE_KEY` (made with `kubectl create secret`, see `config/github/demo-github.yaml` and [SETUP_GIT_APPS.md](../../SETUP_GIT_APPS.md)); the backend mints installation tokens from them. fncli works out the provider from the node. Everything the node does (reading the repos, `verify-git-secret`, `merge-results-pr`) uses tokens the backend mints, built like Dagster's clients (`GitAPIFactory`). The trigger repo's branches, files and pull requests (`trigger`, `open-pr`, `create-gitea-branch`, `commit-gitea-file`, `create-gitea-pr`, `merge-gitea-pr`) are the researcher's work: on Gitea the admin login, on GitHub `RESEARCHER_GIT_TOKEN`, or else the token of `gh auth login`. fncli never creates or deletes GitHub repos, tokens or Apps.

## Real projects

`fncli project` runs a real project against the dev node. Each project is a folder `projects/NAME/`: its database for the chart (`values.yaml`), its dataset (`readSchema` and `writeSchema` in `values.yaml`, rendered by the chart as a Dataset and NodeSecret resource), its trigger file (`trigger.json`: the image, and anything else the task is asked for), and the settings of `run` in `project.env` (`RUN_TIMEOUT`), which wins over `.dev.env` and the shell. Its node project is in `config/projects/NAME.yaml`, if it has one. Run it from inside the repo. `setup`, `run`, `teardown` and `down` talk to the node, so they need the context file (`--context`).

```bash
fncli project deploy              # install/upgrade the release: Postgres + every project's database
fncli project build NAME      # docker build + push of the image
fncli project seed NAME       # load the dummy data (recreates its schemas); needs `deploy`; safe to rerun
fncli project setup NAME      # wait for the dataset to sync, then `gitea setup` and `kubectl apply` of config/projects/NAME.yaml if it has one; needs `deploy`; safe to rerun
fncli project launch NAME        # start-sensor, then trigger --pr --merge --watch with trigger.json; DEV_ENV in the shell is added to the task's env, FULL=1 leaves it out
fncli project launch NAME --local  # the image of trigger.json in docker against the database, no node
fncli project teardown NAME   # kubectl delete config/projects/NAME.yaml: NAME's project and repositories (dataset, Gitea repos stay)
fncli project down            # teardown every project, then uninstall the release and with it the datasets (secrets and database files stay)
```

`deploy` runs `helm upgrade --install` of the `projects` release. `seed` and `setup` check it is installed (if not, they tell you to run `deploy`). `seed` runs the project's `seed.sh` over `kubectl exec` (which recreates its schemas). The chart renders each database's Dataset and NodeSecret, which reads the generated login from the chart's secret. `setup` waits for them to sync, then, if `config/projects/NAME.yaml` exists, runs `fncli gitea setup` and `kubectl apply` of it with `config/gitea.yaml`, and waits for every resource to sync. See [projects/README.md](../../projects/README.md).

## Maintenance

After changing dependencies in `engine/pyproject.toml`, or when a new command is missing or you get `No module named 'fncli'`, run `mise run setup` again from the checkout you want.

fncli's dependencies are the `cli` extra in `engine/pyproject.toml`; its Dagster code is
`engine`, shared with the code location, and its nexus-api client is `fednode/clients/nexus`.

## Uninstall

Delete `.venv` at the repo root. The `fncli` command goes with it, and your repo files are not touched.

An old pipx install is separate: `pipx uninstall phems` removes it. `pipx ensurepath` may have added a block to your shell config (a `# Created by pipx` comment in `~/.bashrc`); delete it by hand if nothing else you use needs it.

## Layout

```
fednode/cli/
  cli.py            click group; loads .dev.env and registers commands
  cmds/             the commands
    common.py       env config classes and the Gitea and backend API builders
    target.py       the context option, the project of a step command, and the backend client for the node
    gitea.py        `fncli gitea setup`: Gitea repos and OAuth Secrets for a node config file
    demo.py         the pull request walk on a synced Project resource
    project.py      `fncli project`: real projects: release, seed, image, setup (wait, gitea setup, kubectl apply), run, teardown (kubectl delete)
    trigger.py      trigger: a trigger file by pull request, or (later) by API
    actions.py      open-pr, the e2e checks' version of it
    node_project.py the project healthcheck, and the find/init helpers the others use
    repository.py   Gitea repos and nexus-api repository records, for the simulation and the commands that read them
    secret.py       verify-git-secret, and the OAuth secret the simulation writes
    pr.py           the individual PR steps
    sensor.py       start/stop/status of the Dagster sensors
    hello_world.py  install check
  backend.py        FncliBackendAPI: fednode.clients.nexus.client.BackendAPI plus the forced deletes only the dev CLI makes
  context.py        the context file (bootstrap/context.yaml): schema and loader
  node_config.py    the files in config/: load them, and kubectl apply, delete and wait on them
  gitea.py          Gitea admin client on top of app.gitea
  k8s.py            host-side kubeconfig loading
```

fncli imports the nexus-api client and its models from the shared `fednode` package (`fednode.clients.nexus.client`,
`fednode.clients.nexus.models`, ...), the Dagster client (`fednode.clients.dagster.client`) and the git clients (`fednode.clients.git`). Anything only the CLI needs lives here,
never in `engine` or the shared clients.

## Simulation (several providers, repositories and projects)

`fncli simulate-setup`, `simulate-run`, `simulate-check` and `simulate-teardown` run a multi-provider simulation on the dev cluster
(`fednode/cli/cmds/simulate.py`, logic in `fednode/cli/simulation.py`). Four projects (`SimOne` to `SimFour`) are assigned three trigger repositories and
two results repositories over two `GitProvider`s: the cluster's Gitea under its own name, and under an alias host `gitea-b` (a
Kubernetes ExternalName service the setup creates, so the providers' `uri` stay unique). One project watches repositories on both
providers, one repository is shared by two projects, and the projects deliver to different results repositories.
`simulate-run --seed N --prs-per-repo N` merges seeded pull requests (watched, invalid, unwatched and failing) in all trigger
repositories at once, waits for the sensors, then checks per project and repository: the right pull requests and tasks, no task shared
between projects, results delivered only to the project's own results repository. It writes a report to `artifacts/simulation/`.
It takes `--context` and needs the node's one Gitea provider (`kubectl apply -f config/gitea.yaml`), whose address the simulation's two providers are made from, and `NAMESPACE` in `.dev.env`. It has not been run. Later: an outage step (break
one provider's token or `api_uri`), then retries.
