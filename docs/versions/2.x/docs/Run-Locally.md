# Run Locally

This guide is for developing the Federated Node: a local cluster that Tilt keeps in step with your code. It takes a Linux or WSL2 machine with nothing installed to a working node, and walks a pull request through it to a results pull request, once against a Gitea inside the cluster and once against a GitHub repository and GitHub App of your own.

**To just try the node**, the way a site installs it (Flux, from a deployment repository in a Docker Gitea), use [Flux with a local Gitea](./Flux-With-Local-Gitea): four steps from nothing to a demo run. For a real cluster, use [Prerequisites](./Prerequisites) and [Deploy: Core](./Deploy-Core). Behind a proxy that re-signs HTTPS, start with [Behind a proxy](./Behind-A-Proxy).


## What you end up with

- A local [kind](https://kind.sigs.k8s.io/) cluster with the FN installed, and a Gitea running inside it.
- A small demo database, registered with the node as a dataset (a Kubernetes resource that the nexus operator syncs).
- `fncli`, a command-line tool, on your PATH. `kubectl apply` of the files in `config/` sets a node up, and `mise run project run` walks one pull request through it, one confirmed step at a time: it opens and merges a pull request, waits for the task to run, and merges the results pull request. `kubectl delete` cleans up. [Using fncli](./Using-fncli) explains the files.


## 1. Install the tools

Install four yourself:

| Tool | Why |
|---|---|
| `git`, `curl` | clone, installers |
| Docker | builds the images, runs kind and the local registries. `docker ps` must work without `sudo` ([install](https://docs.docker.com/engine/install/)) |
| [mise](https://mise.jdx.dev/) | installs everything else, pinned in the repo's `mise.toml`, and runs the repo's `mise run` tasks |

On Debian, Ubuntu or WSL:

```sh
sudo apt update
sudo apt install -y git curl
curl https://mise.run | sh
echo 'eval "$(~/.local/bin/mise activate bash)"' >> ~/.bashrc     # zsh: ~/.zshrc and `mise activate zsh`
```

Open a new terminal. Everything else (Python 3.12, kubectl, helm, kind, tilt, flux, sops, age, yq, jq, gh and `fncli`) comes from `mise run setup` in step 4, at the versions the repo pins.

## 2. Clone

```sh
git clone https://github.com/Aridhia-Open-Source/PHEMS_federated_node.git
cd PHEMS_federated_node
git checkout dagster-develop
```

Run every command from here on from the repo root, unless a step says otherwise.

One dev cluster has one owner at a time. To work in a second copy of the repo, tear the first down, or deploy with `--force-owner`. `mise run worktree --name <dir> --branch <branch>` makes a sibling copy with your local config files copied over.


## 3. Local config

Two files, both gitignored. Do this before the cluster step. `mise run configure` copies them from the examples, and never overwrites one that exists:

```sh
mise trust               # if mise asks
mise run configure       # .dev.env and k8s/federated-node/dev.values.yaml
```

In `.dev.env`, set:

| Variable | Set it to |
|---|---|
| `KEYCLOAK_FIRST_USER_EMAIL` | your email. It is your admin login for the API |
| `KEYCLOAK_FIRST_USER_PASSWORD` | a password you will remember. Quote it if it has special characters, because bash reads the file |

Leave `CLUSTER_NAME=fn`, `NAMESPACE=fn` and `RELEASE_NAME=fn-dev` as they are, and leave the other lines alone. The cluster name and namespace are written into the Tiltfile, the example files and the port-forward scripts. Your own names go in your own copies of the files in `config/` (later steps), not here.

In `k8s/federated-node/dev.values.yaml`, set `nodeId` to a name for your node (any text; it is required, and names the node in the results it delivers). Leave `db.host` as `db.fn.svc`, which has to match `NAMESPACE`, and every image `tag` as `latest`. The Gitea block is already switched on, and the chart generates its admin password.


## 4. Install fncli

Do this before the deploy in step 5: `mise run deploy` runs `fncli project deploy`.

```sh
mise run setup
fncli hello-world        # Hello, world!
```

`mise run setup` installs fncli, editable, into `.venv` at the repo root. With mise activated, `fncli` is on your PATH anywhere in the repo. The install belongs to that checkout, so a worktree needs its own `mise run setup`. If you installed fncli with pipx before, remove that copy: `pipx uninstall phems`.

Make your **context file**. It says which node fncli works on, and which project and way `fncli trigger` uses when you do not say. It is gitignored, so it stays local:

```sh
cp bootstrap/examples/context.yaml bootstrap/context.yaml
```

The example already matches this guide: nexus-api at `http://localhost:5000`, the kubectl context `kind-fn`, the Keycloak namespace, and `.dev.env` as the env file. Set `defaults.project` to the demo you run: `demo` or `demo-github`.


## 5. Cluster and deploy

```sh
mise run helm deps       # fetch the chart's subcharts (a fresh clone has none)
mise run cluster up      # a local registry, two pull-through caches, and a kind cluster called fn
mise run deploy          # build every image, install the chart (up to 10 minutes)
```

The first run is slow, because Docker has no cache yet. At the end `mise run deploy` prints the database passwords the chart generated. It runs `helm upgrade --install`, so it is safe to rerun for chart changes; use `mise run teardown` first to start from empty data. It also stops a running Tilt, so deploy first and start Tilt after.

Start Tilt in a second terminal and leave it running:

```sh
tilt up --stream
```

Wait until its resources are green. Once the Dagster code location has loaded, the `dagster-reload` resource prints the list of URLs: that is your ready signal.

| What | Where |
|---|---|
| nexus-api | http://localhost:5000 (docs at `/docs`) |
| Gitea | http://localhost:4000 |
| Dagster UI | http://localhost:3000 |
| Keycloak | http://localhost:8080 |
| nexus UI | http://localhost:8088/nexus-ui/ |
| Tilt dashboard | http://localhost:10350 |

Check that it is healthy:

```sh
kubectl config current-context        # kind-fn
kubectl get pods -n fn                # all Running, a gitea pod among them
kubectl get jobs -A                   # the *-db-init jobs Completed (keycloak-realm-init is a Deployment: its pod stays Running)
source .dev.env
curl -sS -X POST localhost:5000/login \
  -F "username=$KEYCLOAK_FIRST_USER_EMAIL" \
  -F "password=$KEYCLOAK_FIRST_USER_PASSWORD" | jq -r .token
```

The login prints a token when nexus-api and Keycloak work. Do not paste it anywhere.


## 6. The demo database

Both demos use one dataset, `demo-db`: a tiny Postgres with a `cdm.person` table of three rows and an empty `results` schema, in its own `projects` release.

```sh
fncli project deploy                 # the release: the database, its role and secret
fncli project seed demo          # the schemas and rows
fncli project setup demo         # waits for demo-db (and its secret) to sync to the node
kubectl get pods -n projects     # the database Running
```

The Dagster sensors run from the chart's defaults, so there is nothing to start. `fncli sensor-status` shows them; if it says a sensor is not found, Dagster is still loading its code: wait a minute and run it again. Switching sensors off and on is in [Operations](./Operations#start-the-sensors).


## 7. The Gitea demo

Everything lives in the cluster's Gitea, so nothing outside is needed. The demo is two files in `config/`, `gitea.yaml` (the git provider) and `repositories.yaml` (the OAuth app secrets and the two repositories), and the project in `projects/demo/config`, which assigns the dataset.

```sh
fncli gitea setup -f config/gitea.yaml -f config/repositories.yaml    # the Gitea repositories, and a Kubernetes Secret with each one's OAuth app
kubectl apply -f config/                 # the provider, NodeSecrets and repositories
kubectl kustomize projects/demo/config | flux envsubst | kubectl apply -f -   # the project (uses demo-db)
kubectl get fn -n fn-operator                     # each resource's Synced and Message: wait for them all to sync
mise run project run demo projects/demo/examples/specs/demo.json --guided   # the guided pull request walk
```

Sign in first for the run: `mise run login --username dagster --password <the System user's password>` ([Using fncli](./Using-fncli#the-login) says where it is). `fncli gitea setup` keeps a Secret that exists, so it is safe to rerun. The nexus operator syncs the applied resources to nexus-api, and says in `Message` what a resource is waiting for.

`mise run project run` creates and deletes nothing. It first reads the project's Project resource, and stops, showing the operator's message, if it is not synced, so apply first. Before each step it says what the step does and shows the equivalent command. **Enter** runs it, **s** skips it, **q** quits. After each step it prints `Open:` addresses for your browser, and the objects it made. The pull request step waits up to 5 minutes for the task to run. Log in to the Gitea pages as `gitea_admin`. Useful options:

- `-y` runs every step without asking.
- `--from N` starts at step N, for example after a failed step.

Run the demo again as often as you like. `mise run project run demo projects/demo/examples/specs/demo-failing.json` makes the task fail on purpose, to see the failure path. Without the guided checks, `fncli trigger --pr --merge --watch projects/demo/examples/specs/demo.json` opens, merges and follows a pull request directly.

Clean up:

```sh
kubectl kustomize projects/demo/config | flux envsubst | kubectl delete -f -       # the project, repositories and NodeSecrets (config/gitea.yaml stays)
```

The operator soft-deletes the records, and keeps anything another project still uses. The Gitea repos, OAuth apps and Secrets stay, and the next run reuses them. The dataset `demo-db` is the projects chart's, so the delete does not touch it.


## 8. The GitHub demo with your own repository

fncli never creates or deletes GitHub repositories, tokens or Apps. You make them, and your files point at them.

1. **Create the repository** on GitHub, under an account or organisation you control. It must already have a commit on its default branch (tick "Add a README"). One repository plays both roles: the trigger and the results repository.
2. **Create a GitHub App** and install it on only that repository, as in [Set up a project](./Set-Up-A-Project#github): Contents and Pull requests with read and write, webhook off. Note the **App ID** and the **installation ID**, and generate a private key.
3. **Keep the key outside the repo**, for example:

   ```sh
   mkdir -p ~/.config/phems
   mv <where the browser saved it>/<app>.private-key.pem ~/.config/phems/<your-app>.private-key.pem
   chmod 600 ~/.config/phems/<your-app>.private-key.pem
   ```
4. **Add the two ids to `.dev.env`**, which is the env file your context names:

   ```sh
   GH_APP_ID=<your App ID>
   GH_INSTALLATION_ID=<your installation ID>
   ```
5. **Give fncli a researcher token.** The demo's pull requests into the trigger repository are your own work, not the node's, so they do not use the App. Either run `gh auth login`, or put `RESEARCHER_GIT_TOKEN=<token>` in `.dev.env`, a personal access token that can write to the repository.
6. **Copy the example and edit the copy.** The file is `config/github/demo-github.yaml`:

   ```sh
   cp config/github/demo-github.yaml config/github/<your-name>-github.yaml
   ```

   | Change | Where |
   |---|---|
   | The repository address | Both Repositories' `spec.uri`, and the project's `repository:` under `triggers` and `results`: all four places, `https://github.com/<owner>/<repo>` |
   | The NodeSecret name | The NodeSecret's `metadata.name`, and `spec.secret` of both Repositories. Lowercase letters, digits, `-` and `.` only |
   | The Kubernetes Secret name | The NodeSecret's `spec.fromSecret.name`, and the `kubectl create secret` below |
   | `watchDir` and `targetDir` | The project. Directories in your repository, for example `mgmt/requests/` and `mgmt/results/`. They must not overlap, because the results pull requests go to the same repository and must not look like triggers |
   | `baseBranch` | The project, in both places: your repository's default branch |
   | The project name | The project. Different from your Gitea project's |

   Leave the GitProvider and the dataset `demo-db` as they are.
7. **Store the App's values, apply, demo, delete:**

   ```sh
   kubectl create secret generic phems-sandbox-github-app -n fn-operator \
     --from-literal=APP_ID="$GH_APP_ID" --from-literal=INSTALLATION_ID="$GH_INSTALLATION_ID" \
     --from-file=PRIVATE_KEY=$HOME/.config/phems/<your-app>.private-key.pem
   kubectl apply -f config/github/<your-name>-github.yaml
   kubectl get fn -n fn-operator                     # wait for every resource to sync
   mise run project run <your-project> projects/demo/examples/specs/demo.json --guided
   kubectl delete -f config/github/<your-name>-github.yaml
   ```

   `GH_APP_ID` and `GH_INSTALLATION_ID` must be set in your shell (`set -a; source .dev.env; set +a`). The demo asks nexus-api for a token for each repository and calls GitHub with it, then opens a pull request into your repository, merges it, and later merges the results pull request, which you can watch in your repository.

Nothing is deleted in your GitHub repository, and the dataset stays.


## Day to day with Tilt

Tilt watches the code and updates the running pods. You do not redeploy for code changes.

| You change | What happens |
|---|---|
| `nexus/api/app/`, `engine/` | Files are synced and the process restarts. For Dagster, `dagster-reload` then reloads the code location once the new code server is serving |
| `fednode/cli/`, `engine/tests/`, docs under `engine/` | Nothing: the code server and run pods don't use them |
| `requirements.txt`, `setup.py`, `alembic.ini`, migrations | The image is rebuilt |
| The chart (`k8s/federated-node`) | Run `mise run deploy` (helm upgrade, then restarts the app deployments) |

| Task | Command |
|---|---|
| Stop or open Tilt | `tilt down`, `tilt open` |
| Rebuild one service | `tilt trigger nexus-api` |
| Read the generated database passwords | `mise run show-db-passwords` |
| Serve every docs version with the dropdown and live reload | `mise run docs` (`--port 8001`) |
| Serve one docs version with live reload | `mise run docs --version 2.x` |
| Lint and render the chart without a cluster | `mise run helm lint && mise run helm template` |
| Chart unit tests | `mise run helm tests` |
| Dagster tests, pylint | `mise run tests-dagster`, `mise run pylint` (nexus-api), `mise run pylint engine` (Dagster), `mise run pylint operator` |

`mise tasks` lists every task, with what it does.


## Dev container

An optional alternative to installing the tools on your machine. Open the repo in VS Code and choose **Reopen in Container**; on first create it runs `mise run setup`.

- It uses your machine's Docker (socket) and kind cluster, and shares its network. It reads your `~/.kube/config` live (read-only), so a recreated cluster works without a restart, and keeps its own small overlay that makes `fn` the default namespace for `kind-fn`; your own kubeconfig is never changed, so `kubectl`, `kind` and Tilt work against the same cluster.
- Port-forwards from Tilt land on your machine's `localhost` (nexus-api on `localhost:5000` as usual). Run Tilt in one place at a time, or the ports clash.
- It mounts the checkout's parent folder at the same path as on your machine (and `~/.fn`, the local PV data, likewise). Your Docker resolves volume paths on your machine, so the scripts' `docker run -v "$(pwd)":...` and `FN_DATA_DIR` work unchanged, and the cluster owner recorded inside matches the one recorded outside.
- Git works in it for the main repo and for worktrees in the same parent folder (the layout `mise run worktree` creates). A worktree elsewhere has no git inside the container, because its `.git` points at a main repo the container cannot see.
- After changing `.devcontainer/devcontainer.json` or `.devcontainer/Dockerfile`, rebuild the container (**Dev Containers: Rebuild Container**).
- Its venvs live in the container (`/home/vscode/venvs/`), not in the checkout, so they don't clash with yours.
- Installed tools are kept in the `fn-mise-data` volume, so rebuilds and other worktrees' containers reuse them.
- The cluster ownership rules apply inside it as well: it's the same cluster.
- Behind a TLS-inspecting proxy it trusts the CA that `CUSTOM_CA_FILE` in `.dev.env` or `.generated.env` names (see [Behind a proxy](./Behind-A-Proxy)): before the image is built, `scripts/configure.sh --devcontainer` (the `initializeCommand`) checks the proxy and the CA and copies it to `.devcontainer/proxy-ca.crt`, and the image build adds it to the container's system trust. Rebuild the container after setting the CA up. With no CA nothing changes.


## Troubleshooting

| What you see | What to do |
|---|---|
| `... is for kubectl context kind-fn, but the current one is ...` | `kubectl config use-context kind-fn` |
| `context.yaml not found ...` | `cp bootstrap/examples/context.yaml bootstrap/context.yaml`, or give `--context FILE` |
| `node.env_file ... not found` | The env file must exist in or above the context file's directory. Make `.dev.env` (step 3) |
| `fncli: command not found` | Activate mise in your shell (step 1), then open a new terminal. Or run `mise run setup` if you have not |
| `No such command 'gitea'` or `No module named 'fncli'` | Run `mise run setup` in this checkout. An old pipx copy: `pipx uninstall phems` |
| A resource in `kubectl get fn -n fn-operator` is not synced | Read its `Message`: a Kubernetes Secret that is missing (`fncli gitea setup`, or `kubectl create secret` for GitHub), a dataset that is not on the node (the `fncli project` steps), or a repository not applied yet |
| `No projects deployment: run fncli project deploy first` | `fncli project deploy` |
| `Writing to a GitHub repo needs RESEARCHER_GIT_TOKEN, or gh auth login` | Step 8, item 5 |
| A merged pull request does nothing | `fncli sensor-status`. A sensor turned off by its node setting: `fncli start-sensor --group all`. Do not apply `config/settings.yaml` here: it switches the task launcher off |
| `mise run project run`: `Project ... is not synced to the node yet` | `kubectl get fn -n fn-operator`, fix what the `Message` names, `kubectl apply -f config/gitea.yaml -f config/repositories.yaml` again (and the project: `kubectl kustomize projects/demo/config | flux envsubst | kubectl apply -f -`), then the demo |
| A demo step failed | Fix the cause and rerun with `--from N` |
| `Connection refused` on localhost 5000, 4000 or 3000 | Tilt must be running (`tilt up --stream`) |
| Helm will not render, or the chart's subcharts are missing | `mise run helm deps` |
| `mise run deploy`: `dev cluster is owned by ...` | Tear down from the owning copy, or `mise run deploy --force-owner`. `mise run deploy-owner` shows the owner |
| `mise run deploy` fails on an existing release | It runs `helm upgrade --install`, so rerunning is safe. If the release is stuck, `mise run teardown` then `mise run deploy` |
| `stale postgres data` on reinstall | Postgres only reads its password when it first creates its data. Keep the password secret and the data, or delete both: `mise run teardown` does |
| A resource stays `Terminating` after `kubectl delete` | A project outside the file still uses it (the other demo's repository, say). Delete that project first |
| Pods in `ImagePullBackOff`, or the chart fails on `nodeId` or the database host | A stale or hand-edited `dev.values.yaml`. Compare it with `dev.example.values.yml` |
| A pod is stuck in `CrashLoopBackOff` | `kubectl describe pod <pod> -n fn` and `kubectl logs <pod> -n fn` |


## Teardown and starting over

| Goal | Command |
|---|---|
| Remove a demo project from the node | `kubectl delete -f` its file in `config/` |
| Remove the release and all its data, keep the cluster | `mise run teardown`, then `mise run deploy` again |
| Delete the cluster, keep the registries and their images | `mise run cluster down`, then `mise run cluster up` |
| Delete the cluster and the registries | `mise run cluster down --remove-registries` |
| Teardown, new cluster and deploy in one go | `mise run teardown && mise run cluster down && mise run cluster up && mise run deploy` |

`mise run teardown` wipes the node's data and releases the cluster's owner. It keeps the `projects` release, so the demo database survives. After `mise run teardown` and `mise run deploy`, or the full reset above, run `tilt up --stream` again, then the demo. The sensors start from the chart's defaults; run `fncli start-sensor --group all` only if `fncli sensor-status` shows them stopped. Your `.dev.env`, `dev.values.yaml`, `bootstrap/context.yaml`, your files under `config/` and the App's key file are untouched. The node resources and Secrets in namespace `fn` go with the namespace: run the `fncli gitea setup` and `kubectl apply` of the demo again. After the full reset, run `fncli project deploy` again if `kubectl get pods -n projects` shows nothing.

`fncli project down` deletes every project's node project and uninstalls the release, which removes the datasets' resources. `demo-db` stays `Terminating` while a demo project still uses it: delete that project first (`kubectl kustomize projects/demo/config | flux envsubst | kubectl delete -f -`).
