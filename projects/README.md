# Projects

Run real project images against the dev node. Each one has a real Postgres database with
dummy data, a dataset whose credentials go through a node secret, and results
delivered to Gitea.

The databases are their own Helm release in the `projects` namespace (`chart/`), apart
from the federated-node chart. The node only sees the dataset that the chart registers, at
`db-datasets.projects.svc`. The chart renders each database's Dataset and NodeSecret (namespace `projects`, [ADR 0032](../project/decisions/0032-declarative-node-config-through-an-operator.md)), which the nexus operator syncs to nexus-api.

## Layout

| Path | Committed | What |
|---|---|---|
| `chart/` | yes | the datasets Postgres, plus a database, role and generated password per project |
| `NAME/values.yaml` | yes | the project's `dbs.NAME` entry for the chart: it makes the database, the role and the `db-datasets-NAME` secret (`username` and `password`), and the node's Dataset and NodeSecret for it (`name`, `readSchema`, `writeSchema`): no project, no repos |
| `NAME/seed.sh`, `seed/` | yes | prints the SQL that seeds the database (or what it needs); must be safe to rerun |
| `NAME/docker-bake.hcl` | yes | the `NAME-fn` bake target: builds the task image from `image/` (demo, attacker) or the cloned source (uc1), tagged `localhost:5001/NAME-fn`. `mise run deploy` and `mise run images` build it (uc1 only when its source is there); `fncli project build NAME` builds just this one and pushes it |
| `NAME/image/` | yes | the task image's source, when it lives here (demo, attacker) |
| `NAME/trigger.json` | yes | the trigger file `run` sends: the image the bake file builds, and what else the task is asked for (the attacker's CPU and memory limits). The same format as `triggers/examples/` (uc1, attacker) |
| `NAME/project.env` | yes | the settings of `run` only: `RUN_TIMEOUT`; wins over `.dev.env` and the shell |
| `../config/projects/NAME.yaml` | yes | the node resources of the project's repositories (with their NodeSecrets) and its project, which assigns the dataset by name (uc1, attacker) |
| `sources/NAME/` | no | the image's build context (often its own git repo) |
| `results/NAME/` | no | output of `run --local` |

## Run a project

Needs the dev cluster up with Tilt (port-forwards for nexus-api 5000, Gitea 4000 and Dagster
3000), `fncli` on PATH, and `.dev.env` at the repo root. A project's source may live in
its own repo, so it is not always in this one: clone it into `sources/<name>`. Notes for a
specific project are in `<name>/README.md`.

```bash
fncli project deploy                 # the release: Postgres with every project's database
fncli project build <name>          # the project's image, pushed to the kind registry
fncli project seed <name>           # dummy data into the project's database
fncli project setup <name>          # wait for the dataset to sync, then the repos and project
fncli project run <name> --local    # optional: image straight against the DB, no node
fncli project run <name>            # trigger PR -> task -> results PR in the project's results repo
```

These are `fncli project deploy|seed|setup|build|run` (also `teardown NAME` and `down`, see Clean
up). `seed` and `setup` fail and tell you to run `deploy` if the release isn't installed. `deploy`,
`seed`, `setup`, `run` and `teardown` can be rerun after a failure. If `fncli project`
says "No such command", run `mise run setup` in this checkout.

`deploy` makes the dataset: the chart's Dataset is `dbs.NAME.name` of `values.yaml`, its NodeSecret reads the
Kubernetes secret `dbs.NAME.secret.name` in `projects`, and the schemas are `readSchema` and `writeSchema`.
`setup` waits for the dataset to sync to the node. If `config/projects/NAME.yaml` exists, it then runs
`fncli gitea setup` on it (the Gitea repos, and a Secret with an OAuth app for each NodeSecret), applies it with
`config/gitea.yaml` (`kubectl apply`) and waits for every resource to sync. `setup`, `run`, `teardown` and `down`
talk to the node, so they need your context file (`cp bootstrap/examples/context.yaml bootstrap/context.yaml`).
`run` takes its pull request's project and repositories from the node, not from `.dev.env`, and the task's image
from `trigger.json`. `kubectl get fn -A` shows each resource's Synced and Message.

`run` and `run --local` add `DEV_ENV` from your shell (JSON, e.g. `DEV_ENV='{"EXAMPLE_FLAG": "1"}'`) to the `env`
of the trigger file. A project can use it for a quick dev run (see its README). With no `DEV_ENV`, or with
`FULL=1`, `run` is the whole thing.

## Add a project

1. Put the source in `sources/NAME`. Its image reads the task contract: `CONNECTION_STRING`
   (a full ODBC string, e.g. `driver={PostgreSQL ANSI};Uid=;Pwd=;Server=host,port;Database=;`), `CDM_SCHEMA`, `WRITE_SCHEMA`, and writes results
   to `ARTIFACT_PATH`.
2. Copy an existing project to `projects/NAME`, then change the names and the seed: `values.yaml`
   (`dbs.NAME`, with its `readSchema` and `writeSchema`), `trigger.json` (the image),
   `project.env`, and a copy of a `config/projects/<name>.yaml` for the repos and the project (its dataset name
   is `dbs.NAME.name`).
3. Run `fncli project deploy` (it upgrades the release with the new database, so this works
   on a running cluster), then `build NAME`, `seed NAME`, `setup NAME` and `run NAME`.

`demo` is a no-op demo database (`demo-db`, user `demo_user`, a tiny `cdm.person` table and an empty `results` schema). It has no node project of its own, no `trigger.json` and no `project.env`: the demo node resources (`config/demo.yaml`, or `config/github/demo-github.yaml`) hold the repos and the project, which assigns the dataset by name (`datasets: [demo-db]`), and `triggers/examples/demo.json` is its trigger file. Its task image is at `projects/demo/image`, built by its `docker-bake.hcl` as `demo-fn`.

```bash
fncli project deploy                          # the release: databases, roles, secrets, and the datasets' node resources
fncli project seed demo                   # the schemas and rows
fncli project setup demo                  # waits for the dataset demo-db to sync
fncli gitea setup -f config/gitea.yaml -f config/demo.yaml        # the Gitea repos and OAuth Secrets (Gitea demo only; GitHub: see SETUP_GIT_APPS.md)
kubectl apply -f config/                     # the repos and the project, which assigns demo-db (or config/github/demo-github.yaml)
fncli demo --project demo-gitea              # the pull request walk on the applied node, with the dataset healthcheck (repeatable)
kubectl delete -f config/demo.yaml           # clean up (demo-github: config/github/demo-github.yaml)
```

`fncli demo` creates and deletes nothing: it stops, showing the operator's message, unless the Project resource is synced (`kubectl get fn -A`).

A project that names a dataset that is not on the node does not sync, so run `deploy` and `setup` first.

## Check task isolation

`attacker` is a hostile task image, not a project. It tries to read other runs'
folders, plant symlinks and `../` paths in its output, reach nexus-api, Gitea and the
Kubernetes API, read a service account token or another task's Secret, and keep privileges. Each
attempt prints `BLOCKED` or `LEAKED`; `PLANTED` lines are judged by what delivery does with them.
Run it like any project (`up`, `build attacker`, `seed attacker`, `setup attacker`, `run attacker`), then
read `attack-report.txt` in the delivered `results.zip` in `attacker-results-repo`, and check the zip
holds no symlink or file from outside the run's folder. To plant a Secret to try for, create one
named `task-decoy` in the tasks namespace. `DEV_ENV` can set `OTHER_RUN_ID` (a run's folder
name to try to read) and `SLEEP_SECONDS` (to hang the task and see the pod's deadline end it).

## Clean up

- `fncli project teardown NAME` removes what `setup` applied for NAME: `kubectl delete` of
  `config/projects/NAME.yaml`, its project, repositories and NodeSecrets. The dataset is the chart's, so it
  stays until `down`, as do the Gitea repos, OAuth apps and Secrets. A repository that another project still uses
  stays `Terminating`, with the reason in `kubectl get fn -A`.
- `fncli project down` does that for every project, then uninstalls the release, which removes the
  datasets' resources. The secrets and database files stay, so a later `setup` gets the same data back. If a demo
  project still uses `demo-db`, the dataset stays `Terminating` until you delete the demo project:
  `kubectl delete -f config/demo.yaml` (or `config/github/demo-github.yaml`).
- Start from empty: `kubectl delete ns projects`, then delete
  `~/.fn/data/projects` (Postgres owns it, so you need root or the kind node).
