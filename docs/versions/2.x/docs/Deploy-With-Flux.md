# Deploy with Flux

A site's node is installed, upgraded, reverted and configured from a git repository by Flux, running in the node's own cluster. Why, and what was weighed against it: [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md).

- The **site repository** holds what the site owns: a `HelmRepository` (where the chart comes from), a `HelmRelease` that pins the chart version, the site's `values.yaml`, and its Secrets, SOPS-encrypted. The [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template) is the base for it.
- **Flux** pulls the site repository and upgrades the node to whatever it pins. Nothing reaches into the cluster.
- The site repository lives on a git host the site chooses (GitHub or any other host Flux can reach, or a Gitea of its own). Flux polls it outbound.
- The chart and images come from `ghcr.io/aridhia-open-source`, published by CI ([Which chart version](#which-chart-version)).

## Set up a site

The site starts from the public template, [phems-deployment-template](https://github.com/Aridhia-Open-Source/phems-deployment-template). Its `kustomization.yaml` lists only the namespaces and the chart source, so Flux can be connected before anything is installed. The install is a pull request that switches the rest on.

1. Make the site repository from the template: "Use this template" on GitHub, or import it into the site's own git host (in Gitea, New Migration).
2. Install Flux in the node's cluster: `flux install`.
3. Make the cluster's SOPS key: make an age key (`age-keygen -o bootstrap/sops/<site name>.agekey`), load it into Flux as the Secret `flux-system/sops-age`, and put its public key into `.sops.yaml` as `AGE_PUBLIC_KEY`. Back up the private half ([Flux secrets](./Flux-Secrets)). A site that keeps its Secrets in a vault follows [Flux secrets](./Flux-Secrets) instead.
4. Point Flux at the repository: `SITE_REPO_TOKEN=<read token> mise run flux up <url>`. Nothing is installed yet.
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

CI publishes the chart and the images to `ghcr.io/aridhia-open-source` on every push, as `<Chart.yaml version>-<channel>.<N>`:

| Branch | Version | Use |
| --- | --- | --- |
| `dagster-snapshot` | `2.0.0-dagster-snapshot.N` | builds for showing work early |
| `dagster-develop` | `2.0.0-dagster-alpha.N` | |
| `dagster-main` | `2.0.0-dagster-beta.N` | |

A release (the Create Release workflow) publishes a plain version. Pin one exact version in `helmrelease.yaml`. The versions are listed on the [chart's package page](https://github.com/orgs/Aridhia-Open-Source/packages/container/package/charts%2Ffederated-node).

## Use a site repository on GitHub

A site repository on GitHub (or any git host) needs no Gitea and no mirror. Flux polls it outbound, so the node needs no inbound route.

1. Make the repository from the template ([Set up a site](#set-up-a-site)). Its `.github/workflows/validate.yml` runs the pull request checks in GitHub ([Pull request checks](#pull-request-checks)).
2. Make a read-only token for it (a GitHub fine-grained token with `Contents: read`). Keep it out of the repository.
3. Point Flux at it with the `flux create secret git`, `flux create source git` and `flux create kustomization` commands of step 5 above, using the token and a one-minute `--interval`. If the repository has one folder per cluster, use `--path=clusters/<name>`.

## Try the demo project

The demo project is a small database, a trigger and a results repository on the node's own Gitea, with one task. Its files are `projects/demo/` in the Federated Node repository. On a site made by `mise run flux site create` (Docker Gitea), one command adds it:

```sh
mise run flux project add demo https://github.com/Aridhia-Open-Source/PHEMS_federated_node [--ref <branch|tag>]
```

It makes the Gitea repositories `demo-trigger` and `demo-results` with their tokens, and commits to the site repository: a git provider for the Gitea, the two Repository resources with their NodeSecrets and the tokens encrypted with the site's key (`global/`), and a Flux source and Kustomization of the project's folder (`projects/demo/`). It waits until the demo project is synced and its database is Ready. Then `mise run project run demo projects/demo/examples/specs/demo.json` runs the task. `--path`, `--trigger-repo` and `--results-repo` change the project's folder and repository names.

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

## Try it locally

[Flux dev loop](./Flux-Dev-Loop): the same setup against the dev cluster, with `mise run flux`. `site-example/` is that cluster's site repository, not a template for a real site.
