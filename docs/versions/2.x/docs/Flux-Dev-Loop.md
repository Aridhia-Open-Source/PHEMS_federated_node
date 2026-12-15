# Flux dev loop

Flux delivering the dev node from a test site repository in a Gitea that runs in Docker beside the cluster, to try upgrades, reverts and config changes ([ADR 0031](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0031-gitops-deployment-with-flux.md)). For a real site, see [Deploy with Flux](./Deploy-With-Flux).

Needs the dev cluster (`mise run cluster up`) and `mise run setup` for the pinned `flux` and `sops` CLIs. `up` claims the cluster for your worktree; the node itself is installed by Flux, so run `mise run deploy` only if you want Flux to adopt an existing release. Don't run `tilt up` while Flux owns the release: it redeploys the dev images over it.

```bash
mise run build                    # every image and this chart (as a 0.0.0-dev.<time> version, in FN_CHART_VERSION in .generated.env) into the kind registry
mise run gitea up                 # the Docker Gitea at http://localhost:4000 (stop it with `mise run gitea down`)
mise run flux site create http://localhost:4000/gitea_admin/fn-site https://github.com/Aridhia-Open-Source/phems-deployment-template --overlay site-example/kind --admin-email admin@fn.local
                                  # make gitea_admin/fn-site: the template with `site-example/kind/` over it, the chart version, an age key and the first user's encrypted Secret, installed on main; the password is printed once, and it is the current site (`FN_SITE`)
mise run flux up [--login]        # install Flux, point it at the current site (or `flux up <URL>`), wait for the node; --login signs fncli in as the first user
mise run flux site secret set <name> key=value ...   # an encrypted Secret in the current site, committed to main
mise run flux status              # Flux objects and the release's helm history
mise run flux down                # Flux removes what the site applied (the node, its Secrets), then is removed itself; the site repository stays
```

- `site create` makes the site's age key (`bootstrap/sops/<site name>.agekey`, kept) and encrypts the first user's Secret with a generated password; `--superuser <username>` adds the superuser Secret, otherwise there is none. `up` loads the key into Flux. Nothing comes from `.dev.env`.
- `site-example/kind/` is what the dev loop adds to the [site template](https://github.com/Aridhia-Open-Source/phems-deployment-template): the kind registry as the chart source, the dev values and `helmrelease.yaml`, the `HelmRelease` `fn`; it uses the release name (`fn-dev`) and namespace (`fn`) of `.dev.env`, so Flux adopts a release `mise run deploy` made.
- While Flux owns the release, `mise run deploy` and `mise run teardown` refuse; `mise run flux down` removes the node.
- The dev site values pin the dev images (`latest`), so a version bump changes only the chart.

## The loop

Clone `http://localhost:4000/gitea_admin/fn-site.git` (login `gitea_admin`, password in `.local/gitea/admin-password`), then:

- **Upgrade:** `mise run build`, set `version:` in `helmrelease.yaml` to the new `FN_CHART_VERSION` from `.generated.env`, push. `helm history fn-dev -n fn` shows the new revision.
- **Revert:** `git revert HEAD`, push.
- **Config:** change a value in `values.yaml`, push.
- **Secret:** `sops encrypt -i` in your clone (its `.sops.yaml` has your key); `SOPS_AGE_KEY_FILE=<repo>/bootstrap/sops/fn-site.agekey sops <file>` edits one.

Flux looks every minute; `flux reconcile kustomization fn-site -n flux-system --with-source` skips the wait.
