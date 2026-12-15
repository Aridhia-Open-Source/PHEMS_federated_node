# Projects

A **project** is a real task image run against a real Postgres database with dummy data, on the development node. Its dataset's credentials go through nexus-api's secret, and its results are delivered to Gitea, so it exercises the whole path. This page is for people developing analytics images or the node itself. For a real node, see [Set up a project](./Set-Up-A-Project).

The projects' databases are their own Helm release in the `projects` namespace, apart from the FN chart. The node only sees the dataset that the chart registers (as a Dataset and a NodeSecret resource that the nexus operator syncs to nexus-api), at `db-datasets.projects.svc`. You need the development cluster running ([Run locally](./Run-Locally)).


## What is in a project

Everything a project needs lives in one folder, `projects/<name>/`:

| File | What it is |
|---|---|
| `values.yaml` | The project's entry for the databases chart: it makes the database, the role and a generated password secret (`db-datasets-<name>`, with `username` and `password`), and the node's dataset and its secret for it (`name`, `readSchema`, `writeSchema`). No project, no repositories |
| `seed.sh`, `seed/` | Prints the SQL that fills the database. Must be safe to rerun |
| `docker-bake.hcl`, `image/` | The task image's source and its build target, `<name>-fn` |
| `trigger.json` | The trigger file `run` sends: the image, and whatever else the task is asked for (CPU and memory limits, say) |
| `project.env` | Settings of `run` only: `RUN_TIMEOUT` |

The project and its repositories are node resources in `config/projects/<name>.yaml`, which assign the dataset by name.

`demo` is the smallest project: a database `demo-db` with a role `demo_user`, a tiny `cdm.person` table and an empty `results` schema, and a task image `demo-fn` that writes mock results. It has no project of its own: the demo resources (`config/demo.yaml`, or `config/github/demo-github.yaml`) hold the repositories and the project.


## Run a project

```sh
fncli project deploy                    # install the databases release (safe to rerun)
fncli project build NAME            # build and push the task image
fncli project seed NAME             # load the dummy data
fncli project setup NAME            # wait for the dataset to sync, then the repositories and project
fncli project run NAME              # trigger a pull request, follow the task to the results pull request
```

They are safe to rerun after a failure. `setup`, `run`, `teardown` and `down` talk to the node, so they need your context file ([Using fncli](./Using-fncli#the-context-file)). If `fncli project` says "No such command", run `mise run setup` in this checkout.

`deploy` makes the dataset: it is `dbs.<name>.name` of `values.yaml`, and its secret reads the Kubernetes secret `dbs.<name>.secret.name` in `projects`. `setup` waits for it to sync to the node. If `config/projects/<name>.yaml` exists, it then runs `fncli gitea setup` on it (the Gitea repositories, and a Secret with an OAuth app for each NodeSecret), applies it with `config/gitea.yaml` using `kubectl apply`, and waits for every resource to sync. `kubectl get fn -A` shows each resource's Synced and Message.

`run` takes its pull request's project and repositories from the node, and the task's image from `trigger.json`. It adds `DEV_ENV` from your shell (JSON) to the task's `env`, which is how a quick run is asked for (`DEV_ENV='{"SOME_FLAG": "1"}' fncli project run NAME`). `FULL=1` leaves it out.

To run just the image, against the database and with no node:

```sh
fncli project run NAME --local
```

It needs `fncli` directly. The results land under `projects/results/NAME/`.

### Example: running uc1

A developer changes the uc1 task image and wants to see it run on the dev node. `fncli project build uc1` pushes the image to the local registry, and `fncli project run uc1` opens and merges a pull request with `projects/uc1/trigger.json` in uc1's trigger repository. The node turns it into a task for uc1's project and starts the pod against its default dataset, `uc1-omop`. The command follows the task, and when it succeeds the results arrive as a pull request in uc1's results repository in Gitea.


## Post-install hooks

A site that installs the `projects` release without `fncli` can have the chart seed a database and register its Gitea repositories. Set `dbs.<name>.bootstrap.enabled: true` (off by default, so `fncli project deploy` is unchanged; `projects/demo/values.yaml` holds the demo's `seedSql` and `gitea.config`). The chart then renders two `post-install,post-upgrade` hook Jobs per database, after `db-datasets-init`:

- `bootstrap-seed-<name>` (weight 5) waits for Postgres and loads `seedSql` once. A marker table, `public.fn_project_seed`, makes later runs do nothing, so an upgrade never wipes the data.
- `bootstrap-gitea-setup-<name>` (weight 10), if `gitea.config` is set: retries until Gitea and its admin user are up, then runs `fncli gitea setup` on the config, which makes the repositories and the OAuth Secrets of its NodeSecrets (an existing Secret is kept).

Both rerun on every upgrade and are safe to repeat; they retry rather than fail while the node is still starting. The image is `bootstrap.image` (the node's Dagster image, which has `fncli`). The Gitea Job reads the `gitea-admin` Secret in `bootstrap.nodeNamespace` and writes the OAuth Secrets in `bootstrap.operatorNamespace`, so the node release must be installed first. The Repository and NodeSecret resources themselves are still applied by the site (`kubectl apply`, or Flux). Set the release timeout (Flux `spec.timeout`) to cover the Jobs. See `projects/README.md` for the details.


## Add a project

1. Put the image's source in `projects/sources/NAME` (or in `projects/NAME/image/`). The image reads the task contract ([Analytics container development](./Analytics-Container-Development)): `CONNECTION_STRING`, `CDM_SCHEMA`, `WRITE_SCHEMA`, and it writes to `ARTIFACT_PATH`.
2. Copy an existing project folder to `NAME`, and change the names and the seed: `values.yaml` (`dbs.NAME`, with its `readSchema` and `writeSchema`), `trigger.json` (the image), `project.env`, and a copy of a `config/projects/<name>.yaml` for the repositories and the project.
3. Run `fncli project deploy`. It upgrades the release with the new database, so it works on a running cluster. Then `build`, `seed`, `setup` and `run`.

A dataset name is unique across the node, so two projects cannot share one. A project that names a dataset that is not on the node does not sync, so `deploy` and `setup` the project before applying its project.


## Building images

Images are built with `docker buildx bake`. The repo's root `docker-bake.hcl` holds the node's own images, and each project brings its own `docker-bake.hcl` with one target, `<name>-fn`, found automatically. A project whose source is not there (cloned separately) is skipped.

| Command | What it does |
|---|---|
| `mise run images` | Build and push the node's images and every project's target to the local registry |
| `mise run image --target <target>` | One target; then restart only that deployment |
| `mise run images-release --tag <tag>` | The release group, loaded into your local Docker, not pushed |
| `fncli project build NAME` | Build and push just one project's image |

Dev images are tagged `latest`. `mise run deploy` builds the default group for you.


## Check task isolation

`attacker` is a hostile task image, not a project. It tries to read other runs' folders, plant symbolic links and `../` paths in its output, reach nexus-api, Gitea and the Kubernetes API, read a service account token or another task's secret, and keep privileges. Each attempt prints `BLOCKED` or `LEAKED`, and the `PLANTED` lines are judged by what delivery does with them.

Run it like any project (`deploy`, `build attacker`, `seed attacker`, `setup attacker`, `run attacker`), then read `attack-report.txt` in the delivered `results.zip`, and check the zip holds no symbolic link or file from outside the run's folder. See [Architecture](./Architecture#task-isolation) for what is being tested.


## Clean up

- `fncli project teardown NAME` removes what `setup` applied for NAME: `kubectl delete` of `config/projects/<name>.yaml`, its project, repositories and NodeSecrets. The dataset is the chart's, so it stays until `down`, as do the release and its database. A repository that another project still uses stays `Terminating`, with the reason in `kubectl get fn -A`.
- `fncli project down` does that for every project, then uninstalls the release, which removes the datasets' resources. The secrets and database files stay, so a later `setup` gets the same data back. If a demo project still uses `demo-db`, the dataset stays `Terminating`: delete the demo project first.
- To start from empty: `kubectl delete ns projects`, then delete `~/.fn/data/projects`. Postgres owns it, so that needs root or the kind node.

The repo's [projects/README.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/projects/README.md) is the source for this page.
