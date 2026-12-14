# Deploy with Flux

A site's node is installed, upgraded, reverted and configured from a git repository by Flux, running in the node's own cluster. Why, and what was weighed against it: [ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md).

- The **site repository** holds what the site owns: a `HelmRepository` (where the chart comes from), a `HelmRelease` that pins the chart version, the site's `values.yaml`, and its Secrets, SOPS-encrypted. The [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template) is the base for it.
- **Flux** pulls the site repository and upgrades the node to whatever it pins. Nothing reaches into the cluster.
- The site repository lives on a git host the site chooses (GitHub or any other host Flux can reach, or a Gitea of its own). Flux polls it outbound.
- The chart and images come from `ghcr.io/aridhia-open-source`, published by a `v*` tag.

## Set up a site

1. Optional: deploy the node once with Helm ([Deploy: Core](./Deploy-Core)). Flux adopts this release later, or installs the node itself.
2. Install Flux: `flux install`.
3. Choose where the site's Secrets come from, SOPS (the default) or a vault, and set it up: [Flux secrets](./Flux-Secrets).
4. Make the site repository on the site's git host from the [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template):
    - `helmrepository.yaml`: `url: oci://ghcr.io/aridhia-open-source/charts`, drop `insecure`.
    - The namespace `fn` appears in `helmrelease.yaml`, `helmrepository.yaml`, the files under `secrets/` and the `configMapGenerator` in `kustomization.yaml`: change all of them to the node's namespace.
    - `helmrelease.yaml`: `releaseName` is the one step 1 used, so Flux adopts that release rather than installing a second node; `version` is the chart version to run.
    - `values.yaml`: drop the `image` and `tag` lines, set the site's own values. Secret values never go here.
    - `secrets/`: the first user's login, as [Flux secrets](./Flux-Secrets) describes for the path the site chose.
5. Point Flux at it, as `scripts/flux.sh up` does:

    ```bash
    flux create secret git fn-site-auth -n flux-system --url=<site repo URL> --username=<user> --password=<token>
    flux create source git fn-site -n flux-system --url=<site repo URL> --branch=main --secret-ref=fn-site-auth
    flux create kustomization fn-site -n flux-system --source=GitRepository/fn-site --path=./ --prune=true \
      --decryption-provider=sops --decryption-secret=sops-age
    ```

    Use the repository's clone URL, reachable from inside the cluster.

## Use a site repository on GitHub

A site repository on GitHub (or any git host) needs no Gitea and no mirror. Flux polls it outbound, so the node needs no inbound route.

1. Make the repository from the [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template). Its `.github/workflows/validate.yml` runs the pull request checks in GitHub ([Pull request checks](#pull-request-checks)).
2. Make a read-only token for it (a GitHub fine-grained token with `Contents: read`). Keep it out of the repository.
3. Point Flux at it with the `flux create secret git`, `flux create source git` and `flux create kustomization` commands of step 5 above, using the token and a one-minute `--interval`. If the repository has one folder per cluster, use `--path=clusters/<name>`.

## Try the demo project

The demo project is a small database, a trigger and a results repository on the node's own Gitea, with one task. Its files are `site-example/node-config/` in the Federated Node repository.

1. Set `gitea.enabled: true` in the site's `values.yaml`.
2. Add the files of `site-example/node-config/` to the site repository's `node-config/` by pull request, and list `node-config` in `kustomization.yaml`. They make:
    - a git provider for the node's Gitea;
    - a trigger repository and a results repository, each with a NodeSecret holding its login;
    - the demo dataset, with an execute grant for `/roles/nodeadmin`;
    - the demo project.
3. These must exist first, made from a checkout of the Federated Node repository:
    - the Gitea repositories and the Secrets with their logins: `fncli gitea setup -f gitea.yaml -f demo-repositories.yaml`;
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

## Try it locally

[Flux dev loop](./Flux-Dev-Loop): the same setup against the dev cluster, with `mise run flux`.
