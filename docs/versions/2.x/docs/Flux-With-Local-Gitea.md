# Flux with a local Gitea

This page takes a machine with nothing installed to a node and a demo task run, the way a site installs it: Flux installs the node on a local [kind](https://kind.sigs.k8s.io/) cluster from a deployment repository, and the deployment repository lives in a Gitea that runs in Docker beside the cluster. The steps every site shares (what Flux does, the chart version, secrets, the pull request checks) are on [Deploy with Flux](./Deploy-With-Flux). For a deployment repository on GitHub, see [Flux with GitHub](./Flux-With-GitHub). For editing the code with live reload, see [Run locally](./Run-Locally).

The whole path is four steps: infrastructure, deployment, project, run. Each is one or two `mise run` tasks.


## What you end up with

- A kind cluster `fn` and a registry at `localhost:5001`, holding the images and the chart you built.
- A Gitea in Docker at http://localhost:4000 with an Actions runner, outside the cluster. It holds the deployment repository `gitea_admin/fn-deployment`, and the demo's trigger and results repositories.
- Flux in the cluster, installing the node from the deployment repository's `main` branch. You never run `mise run deploy`.
- The demo project, and a task run through it.


## Before you start

Install `git`, `curl`, Docker (`docker ps` must work without `sudo`) and [mise](https://mise.jdx.dev/), then clone and set up. mise installs every other tool, pinned.

```sh
sudo apt update && sudo apt install -y git curl                  # Debian, Ubuntu, WSL
curl https://mise.run | sh
echo 'eval "$(~/.local/bin/mise activate bash)"' >> ~/.bashrc    # zsh: ~/.zshrc and `mise activate zsh`
```

Open a new terminal, then:

```sh
git clone https://github.com/Aridhia-Open-Source/PHEMS_federated_node.git
cd PHEMS_federated_node
mise trust               # if mise asks
mise run setup           # the pinned tools and fncli
mise run configure       # .dev.env and dev.values.yaml, never overwriting a file
```

Run every command from the repo root. Behind a proxy that re-signs HTTPS, start with [Behind a proxy](./Behind-A-Proxy). Leave `CLUSTER_NAME=fn`, `NAMESPACE=fn` and `RELEASE_NAME=fn-dev` in `.dev.env` as they are: the local site's files use those names.

Do not run Tilt here: it puts the dev images over the release Flux manages.


## 1. Infrastructure

```sh
mise run cluster up      # the kind cluster fn and the local registries
mise run build           # every image and the node chart, into localhost:5001
mise run gitea up        # Gitea at http://localhost:4000 and its Actions runner
```

- `mise run build` pushes the images as `latest` and the chart as a `0.0.0-dev.<time>` version, which it writes to `FN_CHART_VERSION` in `.generated.env`. Flux installs these. The first build is slow: Docker has no cache yet.
- `mise run gitea up` starts Gitea and its runner in Docker, outside the cluster. Its data is in `.local/gitea/`, and the admin is `gitea_admin` with the password in `.local/gitea/admin-password`. There is one Docker Gitea per machine (fixed names, port 4000), shared by every checkout. `mise run gitea down` stops it and keeps the data. A few `Connection reset by peer` lines while it starts are normal.


## 2. Deployment

Make the deployment repository from the [deployment template](https://github.com/Aridhia-Open-Source/phems-deployment-template), then install Flux and point it at it:

```sh
mise run flux deployment create http://localhost:4000/gitea_admin/fn-deployment \
  https://github.com/Aridhia-Open-Source/phems-deployment-template \
  --overlay deployment-example/kind --admin-email you@example.org
mise run flux up --login
```

`flux deployment create`:

- makes `gitea_admin/fn-deployment` from the template, with `deployment-example/kind/` laid over it: the kind registry as the chart source, the dev values, and the `HelmRelease` `fn` for release `fn-dev`, pinned to the chart you built;
- makes the deployment's age key (`bootstrap/sops/fn-deployment.agekey`, kept across runs) and encrypts the first user's Secret with it;
- **generates the first user's password and prints it once**: copy it now. The user is the `--admin-email`;
- commits all of it to `main`, and makes the deployment the current one (`FN_DEPLOYMENT` in `.generated.env`).

Add `--superuser <username>` for a break-glass login ([Auth setup](./Auth-Setup#the-break-glass-superuser)); its password is printed once too. Without it there is no superuser.

`flux up` installs Flux, loads the age key, points Flux at the current deployment (`flux up <URL>` names another), and waits for the node, which takes several minutes on the first install. `--login` then signs fncli in as the first user. Flux looks at the local site every 5 seconds.

```sh
mise run flux status     # Flux objects and the release's helm history
```

`mise run flux deployment use <URL>` makes another deployment the current one. `mise run flux deployment secret set <name> key=value ... [-n <namespace>]` adds an encrypted Secret to the current deployment and commits it to `main` ([Flux secrets](./Flux-Secrets)).

Start the port-forwards in a second terminal and leave them running. They take Tilt's place here:

```sh
mise run portfwd
```

| What | Where |
|---|---|
| nexus-api | http://localhost:5000 (docs at `/docs`) |
| nexus UI | http://localhost:8088/nexus-ui/ |
| Dagster UI | http://localhost:3000 |
| Keycloak | http://localhost:8080 |
| Gitea (Docker) | http://localhost:4000 |


## 3. Project

A project is a self-contained folder in a git repository. The demo is `projects/demo/` in the Federated Node repository: `build/` (its task image), `config/` (the Project and its dataset, as node config), `database/` (the demo database) and `examples/specs/` (task specs). The folder names the project's repositories. Providers, repositories and settings are the site's, not the project's.

```sh
mise run flux project add demo https://github.com/Aridhia-Open-Source/PHEMS_federated_node
```

`flux project add <name> <source>`:

- makes the project's trigger and results repositories in the Docker Gitea (`<name>-trigger` and `<name>-results`), each with a token;
- writes their Repository entries into the deployment's `global/` folder, with the tokens encrypted, and a git provider for the Docker Gitea the first time;
- adds `projects/<name>/source.yaml`: a Flux source and Kustomization for the project's folder;
- waits until the operator has synced the project and its database is Ready.

Options: `--ref <branch|tag>` (default `main`), `--path <dir>` (the project's folder, default `./projects/<name>`), `--trigger-repo <name>` and `--results-repo <name>`.

```sh
kubectl get fn -A        # every resource Synced
```


## 4. Run

`flux up --login` signed fncli in as the first user. The run's steps that mint repository tokens need the System user, so save its login ([Using fncli](./Using-fncli#the-login) says where its password is), then run a task through the project:

```sh
mise run login --username dagster --password <the System user's password>
mise run project run demo projects/demo/examples/specs/demo.json --guided
```

`mise run project run <project> <spec>` takes a task spec: a local path or the address of a raw `http(s)` file. `--guided` stops before each step: **Enter** runs it, **s** skips it, **q** quits. The run opens a pull request in the trigger repository, merges it, waits for the task, and merges the results pull request. It prints `Open:` addresses for your browser; sign in to Gitea as `gitea_admin`. `projects/demo/examples/specs/demo-failing.json` makes the task fail on purpose.

`mise run project run` signs in with the login saved by `mise run login` and needs the port-forwards of step 2.

To let a second person in: `mise run user add colleague@example.org [--role administrator]` prints their username and a temporary password.


## Record the demo for a presentation

[Download the latest deck](assets/demo-deck.pptx) (PowerPoint).

The four steps above can be run as a demo with one screenshot per step, and built into a slide deck. Do it on a cluster you can reset: the run resets the deployment and the node first.

```sh
mise run demo-setup               # once: the tools (Playwright and Chromium, python-pptx) into .local/demo
mise run demo-deck                # run the demo, take the screenshots, build the deck
mise run demo-deck --from-shots   # build the deck from the screenshots you already have
```

`mise run demo-shots` takes the screenshots alone (`--list` shows its steps, `--from <step>` starts partway).

The tools install into `.local/demo/` (gitignored); nothing else is installed on the machine. Screenshots land in `.local/demo/shots/` and the deck is `.local/demo/deck.pptx`.


## Change the node

The deployment repository is the node's config. Work in a clone of http://localhost:4000/gitea_admin/fn-deployment.git (sign in as `gitea_admin`), or commit a branch and merge its pull request as a site would. The Actions runner checks each pull request ([Pull request checks](./Deploy-With-Flux#pull-request-checks)).

- **Upgrade:** `mise run build`, set `version:` in `helmrelease.yaml` to the new `FN_CHART_VERSION` from `.generated.env`, push. `helm history fn-dev -n fn` shows the new revision. The deployment's values pin the images to `latest`, so a version bump changes only the chart.
- **Revert:** `git revert HEAD`, push.
- **Config:** change a value in `values.yaml`, push. Sensors are on by default; a Setting in the deployment repository changes them ([Operations](./Operations#start-the-sensors)).
- **Secret:** `mise run flux deployment secret set <name> key=value ...`.

`flux reconcile kustomization fn-deployment -n flux-system --with-source` skips the wait for the next look. While Flux owns the release, `mise run deploy` and `mise run teardown` refuse.


## Clean up

| Goal | Command |
|---|---|
| Remove Flux and what the deployment applied, keep the deployment repository | `mise run flux down` |
| Remove Flux, the node and project releases, the node config and their data | `mise run flux purge` |
| Stop the Docker Gitea and its runner (data kept in `.local/gitea/`) | `mise run gitea down` |
| Delete the cluster | `mise run cluster down` (`--remove-registries` also deletes the registries) |

`flux down` has Flux remove what the deployment applied. `flux purge` goes on to delete every node config resource left in the cluster (providers, repositories, projects), so the next deployment starts clean. The Docker Gitea keeps the repositories, `.local/gitea/` and `bootstrap/sops/` stay, so a rerun reuses them. Delete `.local/gitea/` for an empty Gitea.


## Troubleshooting

| What you see | What to do |
|---|---|
| `flux deployment create`: `run mise run build first` | `mise run build` writes the chart version it needs |
| `flux deployment create`: `... already exists` | The deployment repository is there: `mise run flux deployment use <URL>`, or pick another name |
| Pods in `ImagePullBackOff` | `mise run build` was skipped or the registry is down; build again, the pods pull again |
| The Gitea has another checkout's data | One Docker Gitea per machine. `mise run gitea down` then `mise run gitea up` from this checkout, and delete `.local/gitea/` for an empty one |
| The pull request check stays queued | `docker logs fn-demo-act-runner --tail=80` |
| The HelmRelease is not Ready | `flux get helmreleases -n fn` and `kubectl describe helmrelease fn -n fn` say why |
| `mise run deploy` or `teardown`: `Flux manages the release in fn` | `mise run flux down` first |
| `Connection refused` on localhost 5000, 3000 or 8080 | `mise run portfwd` must be running |
| `flux project add` waits for a resource that never syncs | `kubectl get fn -A`: read its `Message`, as in [Run locally](./Run-Locally#troubleshooting) |
| A second install shows an old project's resources | `mise run flux purge` removes the earlier deployment's node config, not only `flux down` |
