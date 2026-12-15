# Deploy with Flux

A site's node is installed, upgraded, reverted and configured from a git repository by Flux, running in the node's own cluster. Why, and what was weighed against it: [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md).

- The **site repository** holds what the site owns: a `HelmRepository` (where the chart comes from), a `HelmRelease` that pins the chart version, the site's `values.yaml`, and its Secrets, SOPS-encrypted. The [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template) is the base for it.
- **Flux** pulls the site repository and upgrades the node to whatever it pins. Nothing reaches into the cluster.
- The site repository lives on a git host the site chooses (GitHub or any other host Flux can reach, or a Gitea of its own). Flux polls it outbound.
- The chart and images come from `ghcr.io/aridhia-open-source`, published by CI ([Which chart version](#which-chart-version)).

## Where does the site repository live?

The steps below are the same wherever it lives. Only where the repository is, and how Flux reaches it, differ:

- **On GitHub (or another host Flux can reach):** [Flux with GitHub](./Flux-With-GitHub). The real-site path. Flux polls the repository outbound, and the node needs no inbound route.
- **In a Gitea in Docker on your own machine:** [Flux with a local Gitea](./Flux-With-Local-Gitea). The same install on a local kind cluster, from nothing to a demo task, with the `mise run flux` tasks. `site-example/kind/` is that cluster's overlay, not a template for a real site.

## Set up a site

The site starts from the public template, [phems-deployment-template](https://github.com/Aridhia-Open-Source/phems-deployment-template). Its `kustomization.yaml` lists only the namespaces and the chart source, so Flux can be connected before anything is installed. The install is a pull request that switches the rest on.

1. Make the site repository from the template: "Use this template" on GitHub, or import it into the site's own git host (in Gitea, New Migration). On the local Gitea, `mise run flux up` makes it for you ([Flux with a local Gitea](./Flux-With-Local-Gitea#3-install-flux-and-make-the-site-repository)).
2. Install Flux in the node's cluster: `flux install`.
3. Make the cluster's SOPS key: `mise run flux sops-key --site <checkout of the site repository>`, from a checkout of the Federated Node repository with `mise run setup` and `mise run configure` done (the task reads `.dev.env`), and kubectl pointing at the node's cluster. It makes the age key, loads it into Flux and writes the public key into `.sops.yaml` as `AGE_PUBLIC_KEY`. Back up the private half ([Flux secrets](./Flux-Secrets)). A site that keeps its Secrets in a vault follows [Flux secrets](./Flux-Secrets) instead.
4. Point Flux at the repository, with a read-only token for it. Nothing is installed yet. ([Flux with GitHub](./Flux-With-GitHub) says how to make the token and which path to use.)

   ```sh
   flux create secret git fn-site-auth -n flux-system \
     --url=<site repository URL> --username=flux --password=<read-only token>
   flux create source git fn-site -n flux-system \
     --url=<site repository URL> --branch=main --secret-ref=fn-site-auth --interval=1m
   flux create kustomization fn-site -n flux-system \
     --source=GitRepository/fn-site --path=./ --prune=true \
     --decryption-provider=sops --decryption-secret=sops-age --interval=1m
   ```

   `mise run flux connect --repo <url>` does this for the local dev cluster only: it reads `.dev.env`, claims the dev cluster and makes its namespaces. On the local Gitea, `mise run flux up` does it ([Flux with a local Gitea](./Flux-With-Local-Gitea#3-install-flux-and-make-the-site-repository)).
5. Fill in what the template marks `REPLACE_ME`:
   - `helmrelease.yaml`: `version`, the chart version to run ([Which chart version](#which-chart-version)).
   - `values.yaml`:
     - `db.host`: the external Postgres. Dagster's database uses it too.
     - `storage`: the template has Azure Files placeholders (`secretName`, `shareName`); `aws` and `nfs` are the alternatives.
     - `host`, `nodeId`, `integrations.domains` and `firstUserSecret.email`.
   - `secrets/sops/first-user-secret.yaml` and `secrets/sops/superuser-secret.yaml`: replace the `REPLACE_ME` values, then encrypt each in place with `sops -e -i <file>`.
6. In `kustomization.yaml`, uncomment `helmrelease.yaml` and `secrets/sops`. Commit on a branch, open a pull request and merge it. The [pull request checks](#pull-request-checks) run on it. Flux installs the node.

Secret values never go in `values.yaml`.

### Which chart version

Latest for this documentation's branch: `{{ chart_version }}`.

CI publishes the chart and the images to `ghcr.io/aridhia-open-source` on every push, as `<Chart.yaml version>-<channel>.<N>`; [Chart versions](./Deploy-Core#chart-versions) lists the channel of each branch. A release (the Create Release workflow) publishes a plain version. Pin one exact version in `helmrelease.yaml`. The versions are listed on the [chart's package page](https://github.com/orgs/Aridhia-Open-Source/packages/container/package/charts%2Ffederated-node).

## Reach the node and check it

Once the install pull request is merged, Flux installs the node. The first install takes several minutes. Check it from a machine with kubectl pointing at the node's cluster:

- `flux get helmreleases -n <namespace>`: the `HelmRelease` `fn` is Ready;
- `kubectl get pods -n <namespace>`: all Running.

Then check the node itself as [Run locally](./Run-Locally#5-cluster-and-deploy) does: the pods, the jobs, and a login. For a site, reach it at its `host`. On the local cluster, `mise run portfwd` takes the place of the host ([Flux with a local Gitea](./Flux-With-Local-Gitea#5-reach-the-node-and-check-it)).

## Try the demo project

The demo project is a small database, a trigger and a results repository on the node's own Gitea, with one task. Its files are `site-example/node-config/` in the Federated Node repository. This is for a site's cluster that runs the chart's Gitea; to try it on your own machine, use [Flux with a local Gitea](./Flux-With-Local-Gitea#6-the-demo-project) instead.

1. Set `gitea.enabled: true` in the site's `values.yaml`.
2. Add the files of `site-example/node-config/` to the site repository's `node-config/` by pull request, and list `node-config` in `kustomization.yaml`. They make:
    - a git provider for the node's Gitea;
    - a trigger repository and a results repository, each with a NodeSecret holding its login;
    - the demo dataset, with an execute grant for `/roles/nodeadmin`;
    - the demo project.
3. These must exist first, made from a checkout of the Federated Node repository with `fncli` set up for the node ([Using fncli](./Using-fncli#the-context-file): a context file for the node's cluster, and its nexus-api and Gitea port-forwarded to localhost 5000 and 4000):
    - the Gitea repositories and the Secrets with their logins: `fncli gitea setup -f site-example/node-config/gitea.yaml -f site-example/node-config/demo-repositories.yaml`;
    - the demo database: `fncli project deploy --no-node-config`, then `fncli project seed demo`.

## Run it

- **Upgrade:** bump `version` in `helmrelease.yaml` and merge. A failed upgrade is retried twice, then rolled back.
- **Revert:** `git revert` that commit. Reverting the chart does not undo database migrations.
- **Config:** edit `values.yaml` and merge. The values ConfigMap's name carries a hash of its content, so every values change upgrades the release.
- **Check:** `flux get helmreleases -n <namespace>` and `helm history <release> -n <namespace>`.
- **Status on the merge commit (optional):** add `notifications` to `resources` in `kustomization.yaml`, set the repository URL in `notifications/provider.yaml`, and SOPS-encrypt the token in `notifications/git-token-secret.yaml` (a token that may write commit statuses). Flux's notification controller then sets a commit status on the merge commit when the `HelmRelease` upgrade succeeds or fails. It only calls out to the git host, so it works with outbound access alone. It reports after the merge; the pull request check above is what blocks a bad one. Sites that skip it delete `notifications/`.
- **Recover:** an upgrade that breaks Gitea also stops Flux pulling the fix. By hand: `flux suspend helmrelease fn -n <namespace>`, `helm rollback <release> <last good revision> -n <namespace>`, push the fix to the site repository, `flux resume helmrelease fn -n <namespace>`.

## Pull request checks

The site template carries one check for the site repository's pull requests, with a pipeline for each CI system: `.github/workflows/validate.yml` (GitHub Actions), `azure-pipelines.yml` (Azure DevOps) and `.gitea/workflows/validate.yml` (Gitea Actions). Keep the one for the site's CI system and delete the others. All three run `ci/install-tools.sh` (pinned helm, kustomize and yq, fetched with curl) and then `ci/validate.sh`, which fails the pull request when:

- `kustomize build` fails;
- the chart version the `HelmRelease` pins does not render with the site's values (`helm template`, which also checks them against the chart's values schema);
- a file `.sops.yaml` says to encrypt is in plain text.

It needs no cluster, keys or cloud credentials. On Azure DevOps with an Azure Repos repository, add the pipeline as a build validation branch policy on `main`.

`renovate.json` makes Renovate open a pull request for each new chart version. Run Renovate as the site's CI system allows (the GitHub app, or self-hosted on Azure DevOps or Gitea); the client merging the pull request is their sign-off.

## Known gaps

- Gitea needs direct outbound access to the site repository's host when it mirrors one: it does not use the chart's `proxy` or `customCA` yet.
- No nexus UI image is published yet: keep `nexus.ui.enabled: false` (the default).
