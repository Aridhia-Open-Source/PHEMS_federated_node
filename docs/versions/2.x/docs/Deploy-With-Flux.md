# Deploy with Flux

A site's node is installed, upgraded, reverted and configured from a git repository by Flux, running in the node's own cluster. Why, and what was weighed against it: [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md).

- The **deployment repository** holds what the site owns: a `HelmRepository` (where the chart comes from), a `HelmRelease` that pins the chart version, the deployment's `values.yaml`, and its Secrets, SOPS-encrypted. The [deployment template](https://github.com/Aridhia-Open-Source/phems-deployment-template) is the base for it.
- **Flux** pulls the deployment repository and upgrades the node to whatever it pins. Nothing reaches into the cluster.
- The deployment repository lives on a git host the site chooses (GitHub or any other host Flux can reach, or a Gitea of its own). Flux polls it outbound.
- The chart and images come from `ghcr.io/aridhia-open-source`, published by CI ([Which chart version](#which-chart-version)).

## Where does the deployment repository live?

The steps below are the same wherever it lives. Only where the repository is, and how Flux reaches it, differ:

- **On GitHub (or another host Flux can reach):** [Flux with GitHub](./Flux-With-GitHub). The real-site path. Flux polls the repository outbound, and the node needs no inbound route.
- **In a Gitea in Docker on your own machine:** [Flux with a local Gitea](./Flux-With-Local-Gitea). The same install on a local kind cluster, from nothing to a demo task, with the `mise run flux` tasks. `deployment-example/kind/` is that cluster's overlay, not a template for a real site.

## Set up a deployment

The deployment starts from the public template, [phems-deployment-template](https://github.com/Aridhia-Open-Source/phems-deployment-template). Its `kustomization.yaml` lists only the namespaces and the chart source, so Flux can be connected before anything is installed. The install is a pull request that switches the rest on.

1. Make the deployment repository from the template: "Use this template" on GitHub, or import it into the site's own git host (in Gitea, New Migration). On the local Gitea, `mise run flux deployment create` makes it for you ([Flux with a local Gitea](./Flux-With-Local-Gitea#2-site)).
2. Make the deployment's age key, and keep its private half safe ([Flux secrets](./Flux-Secrets)). Put the public key into `.sops.yaml` as `AGE_PUBLIC_KEY`. A site that keeps its Secrets in a vault follows [Flux secrets](./Flux-Secrets) instead.
3. Fill in what the template marks `REPLACE_ME`:
   - `helmrelease.yaml`: `version`, the chart version to run ([Which chart version](#which-chart-version)).
   - `values.yaml`:
     - `db.host`: the external Postgres. Dagster's database uses it too.
     - `storage`: the template has Azure Files placeholders (`secretName`, `shareName`); `aws` and `nfs` are the alternatives.
     - `host`, `nodeId`, `integrations.domains` and `firstUserSecret.email`.
   - `secrets/sops/first-user-secret.yaml` and `secrets/sops/superuser-secret.yaml`: replace the `REPLACE_ME` values, then encrypt each in place with `sops -e -i <file>`.
4. In `kustomization.yaml`, uncomment `helmrelease.yaml` and `secrets/sops`. Commit on a branch, open a pull request and merge it. The [pull request checks](#pull-request-checks) run on it.
5. Point Flux at the repository and install it. With a checkout of the Federated Node repository, `mise run setup` done and kubectl pointing at the node's cluster, give Flux a read token for the repository:

   ```sh
   DEPLOYMENT_REPO_TOKEN=<read token> mise run flux up <deployment repository URL>
   ```

   `flux up` installs Flux, loads the deployment's age key (`bootstrap/sops/<deployment name>.agekey`), points Flux at `main` of the repository (polled every minute), and waits for the node. A site without a checkout does the same with the Flux CLI: `flux install`, a Secret `flux-system/sops-age` holding the age key, then `flux create secret git`, `flux create source git` and `flux create kustomization` with `--decryption-provider=sops --decryption-secret=sops-age`.

Secret values never go in `values.yaml`. Add one later with `mise run flux deployment secret set <name> key=value ...`, which commits an encrypted Secret to the deployment repository (on the local Gitea; elsewhere `sops -e -i` a file in `secrets/sops`).

### Which chart version

Latest for this documentation's branch: `{{ chart_version }}`.

CI publishes the chart and the images to `ghcr.io/aridhia-open-source` on every push, as `<Chart.yaml version>-<channel>.<N>`; [Chart versions](./Deploy-Core#chart-versions) lists the channel of each branch. A release (the Create Release workflow) publishes a plain version. Pin one exact version in `helmrelease.yaml`. The versions are listed on the [chart's package page](https://github.com/orgs/Aridhia-Open-Source/packages/container/package/charts%2Ffederated-node).

## Reach the node and check it

Once the install pull request is merged, Flux installs the node. The first install takes several minutes. Check it from a machine with kubectl pointing at the node's cluster:

- `flux get helmreleases -n <namespace>`: the `HelmRelease` `fn` is Ready;
- `kubectl get pods -n <namespace>`: all Running.

Then check the node itself as [Run locally](./Run-Locally#5-cluster-and-deploy) does: the pods, the jobs, and a login. For a site, reach it at its `host`. On the local cluster, `mise run portfwd` takes the place of the host ([Flux with a local Gitea](./Flux-With-Local-Gitea#2-site)).

## Add a project

A project is a self-contained folder in a git repository (`projects/demo/` is the demo: `build/`, `config/`, `database/`, `examples/specs/`). It names its trigger and results repositories; the site owns the git providers, the Repository entries and the settings (the deployment's `global/` folder). The site applies a project with a Flux source and Kustomization of the project's folder (`projects/<name>/source.yaml`).

On the local Docker Gitea, `mise run flux project add <name> <source>` does all of it, and waits for the operator ([Flux with a local Gitea](./Flux-With-Local-Gitea#3-project)). On a site on GitHub, the repositories and their tokens are the site's own ([Set up a project](./Set-Up-A-Project)); commit the Repository entries, their NodeSecrets and the project's `source.yaml` to the deployment repository in a pull request.

Run a task through it: `mise run login`, then `mise run project run <project> <spec>`, where the spec is a local path or an `http(s)` address ([Using fncli](./Using-fncli#trigger-a-task)).

## Run it

- **Upgrade:** bump `version` in `helmrelease.yaml` and merge. A failed upgrade is retried twice, then rolled back.
- **Revert:** `git revert` that commit. Reverting the chart does not undo database migrations.
- **Config:** edit `values.yaml` and merge. The values ConfigMap's name carries a hash of its content, so every values change upgrades the release.
- **Check:** `flux get helmreleases -n <namespace>` and `helm history <release> -n <namespace>`.
- **Status on the merge commit (optional):** add `notifications` to `resources` in `kustomization.yaml`, set the repository URL in `notifications/provider.yaml`, and SOPS-encrypt the token in `notifications/git-token-secret.yaml` (a token that may write commit statuses). Flux's notification controller then sets a commit status on the merge commit when the `HelmRelease` upgrade succeeds or fails. It only calls out to the git host, so it works with outbound access alone. It reports after the merge; the pull request check above is what blocks a bad one. Sites that skip it delete `notifications/`.
- **Recover:** an upgrade that breaks Gitea also stops Flux pulling the fix. By hand: `flux suspend helmrelease fn -n <namespace>`, `helm rollback <release> <last good revision> -n <namespace>`, push the fix to the deployment repository, `flux resume helmrelease fn -n <namespace>`.

## Pull request checks

The deployment template carries one check for the deployment repository's pull requests, with a pipeline for each CI system: `.github/workflows/validate.yml` (GitHub Actions), `azure-pipelines.yml` (Azure DevOps) and `.gitea/workflows/validate.yml` (Gitea Actions). Keep the one for the site's CI system and delete the others. All three run `ci/install-tools.sh` (pinned helm, kustomize and yq, fetched with curl) and then `ci/validate.sh`, which fails the pull request when:

- `kustomize build` fails;
- the chart version the `HelmRelease` pins does not render with the deployment's values (`helm template`, which also checks them against the chart's values schema);
- a file `.sops.yaml` says to encrypt is in plain text.

It needs no cluster, keys or cloud credentials. On Azure DevOps with an Azure Repos repository, add the pipeline as a build validation branch policy on `main`.

`renovate.json` makes Renovate open a pull request for each new chart version. Run Renovate as the site's CI system allows (the GitHub app, or self-hosted on Azure DevOps or Gitea); the client merging the pull request is their sign-off.

## Known gaps

- Gitea needs direct outbound access to the deployment repository's host when it mirrors one: it does not use the chart's `proxy` or `customCA` yet.
- No nexus UI image is published yet: keep `nexus.ui.enabled: false` (the default).
