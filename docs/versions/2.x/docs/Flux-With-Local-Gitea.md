# Flux with a local Gitea

This page installs the node on your own machine the way a site installs it: Flux installs it on a local [kind](https://kind.sigs.k8s.io/) cluster from a site repository, and a pull request is the install. The site repository lives in a Gitea that runs in Docker beside the cluster. Use it to try installs, upgrades, reverts and config changes through pull requests ([ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md)). The steps every site shares (what Flux does, the chart version, secrets, the pull request checks, known gaps) are on [Deploy with Flux](./Deploy-With-Flux); this page is only what is specific to the local cluster and the Docker Gitea, and `mise run flux up` replaces steps 2 to 4 of its [Set up a site](./Deploy-With-Flux#set-up-a-site). For a site repository on GitHub, see [Flux with GitHub](./Flux-With-GitHub). For everyday development with live reload, see [Run locally](./Run-Locally).


## What you end up with

- A kind cluster `fn` where Flux installs the node from the `main` branch of the site repository `gitea_admin/fn-site`. You never run `mise run deploy`.
- A Gitea in Docker at http://localhost:4000, with an Actions runner that checks each pull request to the site repository. The demo's trigger and results repositories live there too. The chart's own Gitea is off.
- The demo database and the `demo-gitea` project, and `fncli demo` to walk a pull request through it.


## 1. Before you start

Do steps 1 to 4 of [Run locally](./Run-Locally): install the tools, clone, run `mise run configure` and `mise run setup`, and make the context file. Keep `CLUSTER_NAME=fn`, `NAMESPACE=fn` and `RELEASE_NAME=fn-dev` in `.dev.env`: `mise run flux up` refuses other names. The first user in `.dev.env` becomes the node's first admin, through an encrypted Secret in the site repository.

Three more settings in `.dev.env`:

| Variable | Set it to |
|---|---|
| `KEYCLOAK_SUPERUSER_USERNAME`, `KEYCLOAK_SUPERUSER_PASSWORD` | A break-glass login ([Auth setup](./Auth-Setup#the-break-glass-superuser)). Both must be set: SOPS leaves an empty value in plain text, and the install pull request's check refuses it |
| `GITEA_LOCAL_URL` | `http://localhost:4000`. The cluster reaches the Docker Gitea as `gitea-bootstrap:3000`; this tells fncli, on your machine, to use `localhost:4000` instead |

Do not run Tilt here: it puts the dev images over the release Flux manages. A release that `mise run deploy` made already is fine: Flux adopts it (same release name and namespace).


## 2. Cluster, images and the Docker Gitea

```sh
mise run helm deps          # the chart's subcharts (a fresh clone has none)
mise run cluster up         # the kind cluster fn and the local registries
mise run images             # every dev image, into localhost:5001: Flux installs these
mise run gitea-bootstrap    # Gitea at http://localhost:4000 and its Actions runner (data in .local/gitea/)
```

The site's values pin the dev images (`localhost:5001/*:latest`), so without `mise run images` every pod stays in `ImagePullBackOff`. The Gitea admin is `gitea_admin`, and its password is in `.local/gitea/admin-password`.


## 3. Install Flux and make the site repository

```sh
mise run flux publish 0.0.1-dev   # this checkout's chart, as version 0.0.1-dev, into the kind registry
mise run flux up                  # Flux, the age key, and the site repository gitea_admin/fn-site
mise run flux status              # the source and the Kustomization Ready; no HelmRelease yet
```

`mise run flux up`:

- claims the dev cluster for your checkout, and installs Flux;
- makes the cluster's age key (`bootstrap/sops/kind-fn.agekey`, kept across runs) and loads it into Flux, so Flux can decrypt the site's Secrets;
- makes `gitea_admin/fn-site` with only the pull request check on `main`, and pushes the whole install as the branch `demo-install`: the [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template) with `site-example/kind/` laid over it (the kind registry as the chart source, the dev values, and the `HelmRelease` `fn` for release `fn-dev` in namespace `fn`), plus the first-user and superuser Secrets from `.dev.env`, SOPS-encrypted;
- leaves a clone of the site repository in `.local/fn-site`.

Flux checks `main` every 5 seconds. Nothing is installed yet.


## 4. Merge the install pull request

`mise run flux up` pushes the `demo-install` branch but does not open its pull request: you do.

1. Open http://localhost:4000/gitea_admin/fn-site and sign in as `gitea_admin`.
2. Open a new pull request from `demo-install` into `main`.
3. Wait for its check (`ci/validate.sh`, run by the Actions runner) to pass, then merge it.

Flux now installs the node. The first install takes several minutes (the HelmRelease allows 30):

```sh
mise run flux status        # wait for the HelmRelease fn to be Ready
kubectl get pods -n fn      # all Running
```

`flux reconcile kustomization fn-site -n flux-system --with-source` skips the wait for the next check.


## 5. Reach the node and check it

Start the port-forwards in a second terminal and leave them running. They take Tilt's place here.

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

Check it the way [Run locally](./Run-Locally#5-cluster-and-deploy) does: the pods, the jobs, and a login with the first user from `.dev.env`.


## 6. The demo project

The demo's trigger and results repositories go on the Docker Gitea too. The files in `config/` name the chart's Gitea (`gitea.fn.svc:4000`), which is off here, so make copies with the Docker Gitea's address. fncli reads the Gitea admin password from the Secret `gitea-admin` in `fn`, which the chart only makes for its own Gitea, so make it from the Docker Gitea's password:

```sh
kubectl create secret generic gitea-admin -n fn \
  --from-literal=password="$(cat .local/gitea/admin-password)" \
  --dry-run=client -o yaml | kubectl apply -f -
mkdir -p .local/flux-demo
for f in gitea.yaml demo.yaml; do
  sed 's#http://gitea.fn.svc:4000#http://gitea-bootstrap:3000#g' "config/$f" > ".local/flux-demo/$f"
done
```

Then the demo database ([Run locally](./Run-Locally#6-the-demo-database) explains it), the repositories and the project:

```sh
fncli project deploy             # the demo database, its role and secret, and the demo-db dataset
fncli project seed demo          # the schemas and rows
fncli project setup demo         # waits for demo-db to sync to the node
fncli gitea setup -f .local/flux-demo/gitea.yaml -f .local/flux-demo/demo.yaml   # the Gitea repositories and their OAuth Secrets
kubectl apply -f .local/flux-demo/gitea.yaml -f .local/flux-demo/demo.yaml
kubectl get fn -A                # wait for every resource to sync
fncli demo --project demo-gitea  # the guided pull request walk
```

`fncli demo` works as in [Run locally](./Run-Locally#7-the-gitea-demo). Flux leaves alone what you apply with kubectl, and `kubectl delete -f .local/flux-demo/demo.yaml` removes the project again.

**Through the site repository instead.** To keep the demo project's config in git, the way a site keeps its node config, commit the two files to the site repository in a pull request instead of the `kubectl apply`. Git asks for the `gitea_admin` login.

```sh
cd .local/fn-site
git checkout main && git pull
git checkout -b demo-project
mkdir -p node-config && cp ../flux-demo/gitea.yaml ../flux-demo/demo.yaml node-config/
printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - gitea.yaml\n  - demo.yaml\n' > node-config/kustomization.yaml
yq -i '.resources += ["node-config"]' kustomization.yaml
git add -A && git commit -m "Demo project" && git push -u origin demo-project
cd ../..
```

Open and merge its pull request as in step 4, then `kubectl get fn -A` and `fncli demo --project demo-gitea`.


## The loop

Work in `.local/fn-site`, then push, or push a branch and merge its pull request as a site would:

- **Upgrade:** `mise run flux publish 0.0.2-dev`, then set `version: "0.0.2-dev"` in `helmrelease.yaml`. `helm history fn-dev -n fn` shows the new revision. The site's values pin the dev images (`latest`), so a version bump changes only the chart.
- **Revert:** `git revert HEAD`.
- **Config:** change a value in `values.yaml`.
- **Secret:** `sops encrypt -i <file>` (the clone's `.sops.yaml` has your key). To edit one: `SOPS_AGE_KEY_FILE=<repo>/bootstrap/sops/kind-fn.agekey sops <file>`.

While Flux owns the release, `mise run deploy` and `mise run teardown` refuse. `mise run flux down` hands the release back.


## Clean up

| Goal | Command |
|---|---|
| Remove Flux and `fn-site`, keep the release (then `mise run deploy` takes it back to the dev images) | `mise run flux down` |
| Remove Flux, the node and projects releases, and their data | `mise run flux purge` |
| Stop the Docker Gitea and its runner (data kept in `.local/gitea/`) | `mise run gitea-down` |
| Delete the cluster | `mise run cluster down` |

`.local/gitea/`, `.local/fn-site/`, `.local/flux-demo/` and the age key in `bootstrap/sops/` stay, so a rerun reuses them. Delete `.local/gitea/` for an empty Gitea.


## Troubleshooting

| What you see | What to do |
|---|---|
| Pods in `ImagePullBackOff` | `mise run images`; the pods pull again |
| `mise run flux up`: `site-example/kind/helmrelease.yaml is for release fn-dev in namespace fn, .dev.env has ...` | Put `NAMESPACE=fn` and `RELEASE_NAME=fn-dev` back in `.dev.env` |
| The pull request check stays queued | `docker logs fn-demo-act-runner --tail=80` |
| The check fails: `NOT ENCRYPTED: secrets/sops/superuser-secret.yaml has plain data or stringData values` | The superuser settings were empty in `.dev.env` (step 1). Set both, then `mise run flux down` and `mise run flux up`: `up` writes the Secrets only when it makes the repository |
| The HelmRelease is not Ready | `flux get helmreleases -n fn` and `kubectl describe helmrelease fn -n fn` say why |
| `mise run deploy` or `teardown`: `Flux manages the release in fn` | `mise run flux down` first |
| `Connection refused` on localhost 5000, 3000 or 8080 | `mise run portfwd` must be running |
| `fncli gitea setup` cannot reach `gitea-bootstrap` | `GITEA_LOCAL_URL=http://localhost:4000` is missing from `.dev.env` (step 1) |
| A resource in `kubectl get fn -A` is not synced | Read its `Message`, as in [Run locally](./Run-Locally#troubleshooting) |
