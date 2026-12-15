# Flux dev loop

Flux delivering the dev node from a test site repository in a Gitea that runs in Docker beside the cluster, to try upgrades, reverts and config changes ([ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md)). For a real site, see [Deploy with Flux](./Deploy-With-Flux).

Needs the dev cluster (`mise run cluster up`) and `mise run setup` for the pinned `flux` and `sops` CLIs. `up` claims the cluster for your worktree; the node itself is installed by Flux, so run `mise run deploy` only if you want Flux to adopt an existing release. Don't run `tilt up` while Flux owns the release: it redeploys the dev images over it.

```bash
mise run build                    # every image and this chart (as a 0.0.0-dev.<time> version, in FN_CHART_VERSION in .generated.env) into the kind registry
mise run gitea up                 # the Docker Gitea at http://localhost:4000 (stop it with `mise run gitea down`)
mise run flux up                  # install Flux, make gitea_admin/fn-site, push the public site template with `site-example/kind/` over it as the branch demo-install
mise run flux status              # Flux objects and the release's helm history
mise run flux down                # remove Flux and fn-site; the release stays
```

- Merge the `demo-install` pull request in Gitea: that is the first install (or the adoption of an existing release).
- `up` makes the dev age key (`bootstrap/sops/kind-fn.agekey`, kept across runs) and loads it into Flux, fills `secrets/sops/first-user-secret.yaml` (and the superuser one) from `.dev.env` and encrypts it before the first push.
- `site-example/kind/` is what the dev loop adds to the [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template): the kind registry as the chart source, the dev values and `helmrelease.yaml`, the `HelmRelease` `fn`; it uses the release name (`fn-dev`) and namespace (`fn`) of `.dev.env`, so Flux adopts a release `mise run deploy` made.
- While Flux owns the release, `mise run deploy` and `mise run teardown` refuse; `mise run flux down` hands it back.
- The dev site values pin the dev images (`latest`), so a version bump changes only the chart.

## The loop

Clone `http://localhost:4000/gitea_admin/fn-site.git` (login `gitea_admin`, password in `.local/gitea/admin-password`), then:

- **Upgrade:** `mise run build`, set `version:` in `helmrelease.yaml` to the new `FN_CHART_VERSION` from `.generated.env`, push. `helm history fn-dev -n fn` shows the new revision.
- **Revert:** `git revert HEAD`, push.
- **Config:** change a value in `values.yaml`, push.
- **Secret:** `sops encrypt -i` in your clone (its `.sops.yaml` has your key); `SOPS_AGE_KEY_FILE=<repo>/bootstrap/sops/kind-fn.agekey sops <file>` edits one.

Flux looks every minute; `flux reconcile kustomization fn-site -n flux-system --with-source` skips the wait.
