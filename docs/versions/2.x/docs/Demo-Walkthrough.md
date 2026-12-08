# Demo walkthrough

This walkthrough onboards a new site the way a customer would: a GitHub deployment repository describes the node, Flux installs it from there, a project is added by a pull request to that repository, and a merged pull request runs a task whose results come back as a pull request for a person to merge.

To keep it on one laptop, a [kind](https://kind.sigs.k8s.io/) cluster stands in for the customer's cluster, and the node's own Gitea stands in for the git host that holds the project's trigger and results repositories. A real site follows the same steps with its own cluster and git host.

Flux is optional. Everything below can also be done through the API alone ([Set up a project](./Set-Up-A-Project)), or with Flux for part of the config and the API for the rest.

Steps marked **(not yet run)** follow the scripts and workflows in the repository but have not been run end to end in this exact form.

What the demo touches, from the deployment repository to the results pull request:

```mermaid
flowchart LR
    DR[GitHub deployment repository] -->|read by| FX[Flux]
    FX -->|installs| REL[HelmRelease fn]
    FX -->|applies| CR[node-config resources]
    CR -->|synced by the operator to| API[nexus-api]
    PR[Task pull request] -->|merged into| TR[demo-trigger-repo]
    TR -->|polled by| DG[Dagster]
    DG -->|starts| TP[Task pod]
    DG -->|opens| RPR[Results pull request]
```


## Before you start

On the laptop, from a clone of the Federated Node repository:

```bash
mise run configure      # .dev.env and dev.values.yaml, including the first Keycloak user
mise run setup          # the pinned tools (kind, kubectl, helm, flux, sops, age, yq) and fncli
mise run cluster up     # the kind cluster "fn" and a local image registry
cp bootstrap/examples/context.yaml bootstrap/context.yaml   # how fncli reaches the node
gh auth login           # GitHub CLI, with access to the organisation that will hold the deployment repository
```

The organisation sets up two things once: the `pulumi-bootstrap` GitHub environment with the Pulumi GitHub App's id and private key, and a read token Flux uses for the deployment repository. See [pulumi/README.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/pulumi/README.md).


## 1. Pick the chart to demo

The Build workflow publishes the Helm chart and the images to `ghcr.io`. A push to the `actions-sandbox` branch publishes them as `2.0.0-sandbox.N`, without the linters and tests, for quick demo builds. Every push to `dagster-develop` resets `actions-sandbox` to that commit, so a `-sandbox.N` chart holds whatever was last pushed there.

To demo a branch that is not yet on `dagster-develop`, push it to `actions-sandbox` **(not yet run)**:

```bash
git push --force-with-lease origin <branch>:actions-sandbox
```

Expected: the run's summary on GitHub names the chart, for example `oci://ghcr.io/aridhia-open-source/charts/federated-node --version 2.0.0-sandbox.134`. Note the version for step 2.


## 2. Make the deployment repository

The Pulumi bootstrap workflow writes the repository's first files. The `sandbox` flavour is the laptop cluster, the first step in the promotion path sandbox, develop, qa.

```bash
gh workflow run pulumi-bootstrap.yml -R Aridhia-Open-Source/PHEMS_federated_node --ref dagster-develop \
  -f repository=<site>-deployment \
  -f environments=sandbox \
  -f chart_version=2.0.0-sandbox.N
```

The run waits for approval in the `pulumi-bootstrap` environment. Bootstrapping a repository under a new name is **(not yet run)**: the existing deployment repository was bootstrapped this way and then changed by pull requests. GitHub only offers a manual run once the workflow file is on the repository's default branch.

Expected: the repository has `clusters/sandbox/` with:

- `helmrelease.yaml` (the HelmRelease `fn`, pinned to your chart version), `helmrepository.yaml`, `namespaces.yaml` and `values.yaml` (in-cluster Postgres, Gitea and the operator turned on);
- `node-config/`: the in-cluster Gitea as a git provider, and the demo project with its two repositories and their NodeSecrets;
- `projects/`: a HelmRelease that installs the demo database `demo-db` from the Federated Node repository's `projects/chart`. Its source is the branch named in `projects/gitrepository.yaml`: set it to the branch your chart was built from;
- `notifications/`: optional, makes Flux report each reconcile as a commit status.

It also has `.github/workflows/validate.yml` and `ci/`: every pull request to the repository builds and renders each cluster folder before it can be merged. No secret values are written.


## 3. Add the encrypted secrets (site pull request)

Create `.flux.env` in the Federated Node clone (it is gitignored):

```bash
SITE_REPO_URL=https://github.com/<org>/<site>-deployment
SITE_REPO_PATH=clusters/sandbox
SITE_REPO_TOKEN=<read token for the deployment repository>
```

Then:

```bash
mise run flux site-secrets
```

It makes this cluster's age key once (`bootstrap/sops/<kube context>.agekey`, gitignored), encrypts the first Keycloak user and the superuser from `.dev.env` with SOPS, lists `secrets/sops` in the folder's `kustomization.yaml`, and opens a pull request. The private key stays on the laptop and, later, in the cluster.

Expected: a pull request in the deployment repository with `.sops.yaml` and two encrypted files, and a passing validation check. Merge it.


## 4. Point Flux at the repository

```bash
mise run flux up
```

It installs Flux in the cluster, loads the age key so Flux can decrypt the secrets, and creates a Flux source and Kustomization for `clusters/sandbox` on `main`, polled every minute. From now on, every merged pull request in the deployment repository changes the cluster.

If the cluster already runs a node or Flux, use `mise run flux site-install` instead: it **removes Flux, the release and its data** first, then runs `up`.

Expected, once the images are pulled:

```bash
mise run flux status            # source and Kustomization ready
kubectl get helmrelease -A      # fn (namespace fn) and projects (namespace projects) Ready
kubectl get pods -n fn          # nexus-api, nexus-ui, Dagster, the operator, Gitea, Postgres
```

The sensors run with the chart defaults. Nothing needs starting.


## 5. Make the demo's git repositories

The demo project's trigger and results repositories live in the node's Gitea. Forward the node's ports, load the demo data, and create the repositories and their credentials:

```bash
mise run portfwd                       # nexus-api :5000, nexus-ui :8088, Dagster :3000, Gitea :4000
fncli project seed demo                # three rows in demo-db, and an empty results schema
git clone https://github.com/<org>/<site>-deployment ../site
fncli gitea setup -f ../site/clusters/sandbox/node-config/gitea.yaml \
                  -f ../site/clusters/sandbox/node-config/demo-project.yaml
```

`fncli gitea setup` creates `demo-trigger-repo` and `demo-results-repo` in Gitea, with one OAuth app each, and writes their credentials to the Kubernetes Secrets the NodeSecrets read (`demo-trigger-repo-creds`, `demo-results-repo-creds` in namespace `fn-operator`). Secret values never go into the deployment repository.

Expected: `kubectl get fn -A` shows the GitProvider, both NodeSecrets, both Repositories, the Project `demo-gitea` and the Dataset `demo-db` as `Synced`. If one is not, its `Message` says what it waits for ([Node config](./Node-Config#check-it)).


## 6. Add a project through a site pull request

A project is a file in `node-config/`. In the sandbox flavour the bootstrap already commits `demo-project.yaml`, so the demo project is there from the start. Each of the site's own projects is added by a pull request **(not yet run)**:

```bash
cd ../site
git checkout -b add-<project>
cp clusters/sandbox/node-config/demo-project.yaml clusters/sandbox/node-config/<project>.yaml
# edit the names: the Project, its repositories and NodeSecrets, the dataset, and access
echo "  - <project>.yaml" >> clusters/sandbox/node-config/kustomization.yaml
git add -A && git commit -m "feat(node-config): project <project>" && git push -u origin HEAD
gh pr create --fill
```

The validation check renders the folder. A reviewer merges, Flux applies the files within a minute, and the operator syncs each resource to nexus-api. Run `fncli gitea setup` for the new file as in step 5, so its repositories and credentials exist.

Expected: `GET /projects` (or the Projects page in nexus-ui at `http://localhost:8088`) lists the project, with its dataset and both repositories assigned.

Removing the file by another pull request soft-deletes the project and its repositories in nexus-api. The Gitea repositories stay.


## 7. Ask for a task with a pull request

```bash
fncli demo --project demo-gitea
```

The demo reads the Project resource first and stops if it is not synced. Before each step it says what the step does. **Enter** runs it.

1. It opens a pull request in `demo-trigger-repo` that adds one task spec under `specs/`, and merges it.
2. Within a sensor interval, Dagster stores the merged pull request, nexus-api makes a trigger for `demo-gitea`, and the trigger becomes a task.
3. The task pod starts in namespace `tasks` with the `demo-fn` image and reads `demo-db`.

Expected: the task's status goes `PENDING`, `QUEUED`, `RUNNING`, `SUCCESS` (the demo prints each, and waits up to 5 minutes).


## 8. Review the results pull request

Expected: a new branch in `demo-results-repo` with `results.zip`, `spec.json` and `run.json` under `results/`, and a pull request from it. The result's step is `OPENED`.

The demo's next step merges it, as a reviewer would after reading it. Within a sensor interval the result's step becomes `MERGED`.

To see the failure path, run `fncli demo --project demo-gitea triggers/examples/demo-failing.json`: the task ends `FAILED` and nothing is delivered.


## 9. Upgrade the node by pull request

A new chart is one line in `clusters/sandbox/helmrelease.yaml`: `spec.chart.spec.version`. Open a pull request that changes it to a newer `2.0.0-sandbox.N` and merge it. Flux upgrades the release; `kubectl get helmrelease fn -n fn` shows the new version once it is Ready.


## 10. Take it back down

```bash
mise run flux purge     # remove Flux, the releases, their data and volumes
mise run cluster down   # delete the kind cluster
```

The deployment repository stays as it is, ready for the next cluster.


## Read more

- [Deploy with Flux](./Deploy-With-Flux): the same setup for a real site.
- [Node config](./Node-Config): every custom resource the operator syncs.
- [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md): why a site deploys through Flux, and what was weighed against it.
- [ADR 0032](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0032-declarative-node-config-through-an-operator.md): why node config is custom resources synced by an operator.
- [ADR 0030](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0030-fncli-demo-only-walks-the-pull-request-process.md): why `fncli demo` only walks the pull request.
- [flows.md](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/docs/architecture/flows.md): each sensor and job the task passes through.
- [Architecture](./Architecture#how-a-task-runs): the same path, explained.
