# Pulumi

The `bootstrap` project creates one GitHub deployment repository for one or
more environments. The repository is the GitOps boundary: Pulumi owns the
initial Flux and Helm files, and Flux reconciles each environment's committed
state into its cluster.

## Bootstrap

From `pulumi/bootstrap`:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
pulumi stack init <stack>
pulumi config set github:owner Aridhia-Open-Source
pulumi config set repository phems-deployment
pulumi config set environments develop,qa
pulumi config set namespace fn
pulumi config set chart-version <version>
pulumi up
```

The GitHub provider token is read from its normal `GITHUB_TOKEN` environment
variable; use a fine-grained token scoped to the target repository with
contents administration permission. `auto_init` creates `main` before
`RepositoryFile` resources are applied, so a new or imported empty repository
can be initialized safely. `overwrite_on_create` and stable resource names
make subsequent `pulumi up` runs idempotent.

The default chart version follows the chart currently published by the release
workflow (`2.0.0`). Set `chart-version` explicitly when bootstrapping a
different release. The generated repository contains no credentials: provide
environment secrets separately through SOPS or External Secrets before Flux
installs the release. Each environment's files are under
`clusters/<environment>/`.

## GitHub Actions

`.github/workflows/pulumi-bootstrap.yml` runs `pulumi preview` for
same-repository pull requests that change this project. A push to protected
`main`, or a manual dispatch, runs `pulumi up --yes` through the
`pulumi-bootstrap` GitHub environment. Configure required reviewers on that
environment so applying infrastructure is an explicit approval step.

Set these secrets in the `pulumi-bootstrap` environment:

* `PULUMI_GITHUB_APP_ID` - the GitHub App ID.
* `PULUMI_GITHUB_APP_PRIVATE_KEY` - the GitHub App private key.

The workflow uses `actions/create-github-app-token@v1` with owner
`Aridhia-Open-Source` to mint a short-lived token for each job, then passes it
as `GITHUB_TOKEN` to Pulumi's provider configuration and preview/apply steps.
No static GitHub token, Pulumi Cloud token, or backend configuration is
required.

Each job logs into an ephemeral local Pulumi backend. State exists only for the
duration of that job and is discarded afterwards. The workflow is therefore
intended for the one-off bootstrap: rerunning it is not state-aware and may
attempt to recreate or conflict with resources that already exist.

To catch a rerun overwriting what it must not, the apply job mirror-clones the
target repository before `pulumi up` and uploads the clone as a workflow
artifact, then clones again afterwards and fails if `.sops.yaml`, `secrets/` or
`node-config/` changed or vanished (paths absent both before and after are
fine). The workflow cannot decrypt SOPS, so this is a presence and content
check only.

Set repository variables `PULUMI_REPOSITORY` and `PULUMI_ENVIRONMENTS` for the
protected push path. The repository name is also used as the ephemeral Pulumi
stack name. A manual run can override both values from the Actions form, for
example:

```bash
gh workflow run pulumi-bootstrap.yml \
  -f repository=phems-deployment \
  -f environments='develop,qa'
```

`chart_version` (for example `2.0.0-sandbox.117`) sets the chart version every listed
environment pins; leave it empty for the template default. Besides
`clusters/<environment>/`, the run writes `.github/workflows/validate.yml`, `ci/validate.sh` and
`ci/install-tools.sh`: the pull request check, which builds and renders each cluster folder
(`bootstrap/files/repo/ci` holds the scripts, copies of the public deployment template's). Each folder also gets an optional
`notifications/` overlay that makes Flux report reconciles as commit statuses; its README is in
the overlay's `kustomization.yaml`. The SOPS check is skipped in a folder without a `.sops.yaml`.

`sandbox` is a third environment flavour, the laptop cluster (kind) and the first step in the
promotion path sandbox -> develop -> qa. On top of the shared files it renders `projects/` (a
GitRepository for the Federated Node source, sparse-checked out to `projects/chart`, and a
HelmRelease for the per-project chart) and `node-config/` (the demo GitProvider, Repositories
and Project custom resources, plain manifests with no secret material). Its HelmRelease is
named `fn` and sets `disableWait` on install and upgrade so the in-cluster Postgres role hooks
can run, and its values turn on the in-cluster database, Gitea and the operator. It never
writes `secrets/`: add the SOPS-encrypted secrets by hand and list `secrets/sops` in the
kustomization once it exists.

Environments are trimmed, must use lowercase DNS-style names, and must be
unique. The workflow rejects empty, duplicate, or invalid values before
changing the stack. One Pulumi stack manages the target repository and all
of its `clusters/<environment>/` files; environments are not separate
stacks. Pull-request previews use an isolated `pr-<number>` stack and
repository name; previews from forks are skipped because GitHub does not
expose repository secrets to fork workflows.

The workflow URL is
`https://github.com/Aridhia-Open-Source/PHEMS_federated_node/actions/workflows/pulumi-bootstrap.yml`.
