# flux stack: review notes

PRs: #701, #715, #691, #702, #725, #726, #779, #706, #707. Format and statuses: see [README](README.md).


## #701 feat: flux stack (open)

- No review comments.

## #715 docs(adr): 0031 GitOps Flux Deployment (open)

- No review comments.

## #691 feat(gitops): flux deployment (open)

- **CodePint** `scripts/gitea_lib.sh:42`: **Claude:** The site repository is created without `"private": true`, so Gitea makes it public: any Gitea account (researchers included) or anonymous visitor can read the node's values, and later its encrypted Secrets. Add `"private": true` to the create body, as `mirror_to_gitea.sh` in #702 alre.... Status: open

## #702 feat(gitops): mirror to gitea (open)

- No review comments.

## #725 feat(gitops): site secrets management (open)

- **CodePint** `scripts/flux.sh:51`: **Claude:** The key is made only if `bootstrap/sops/age.agekey` is missing, whatever the kubectl context. So `mise run flux sops-key` against a site (as GitOps-Delivery.md says) loads the dev cluster's key, and every site run from that checkout shares one private key. Keep one key file per contex.... Status: open
- **CodePint** `scripts/flux.sh:106`: **Claude:** The password goes into a sed replacement: `&` in it inserts the matched placeholder and `|` or `\` break the expression, so the committed Secret silently holds a different password from `.dev.env`. Fill it with `yq` (`.stringData.PASSWORD = strenv(...)`) or `kubectl create secret --dr.... Status: open

## #726 feat(ci): site CI pipelines (open)

- **CodePint** `site-example/ci/validate.sh:83`: **Claude:** The SOPS check only looks at files whose name matches a `.sops.yaml` path_regex, so a plain Secret committed under another name (e.g. `secrets/sops/db-password.yaml`) is neither encrypted by sops nor caught here, and merges in plain text. Check every `kind: Secret` in `$TMP/built.yaml.... Status: open

## #779 feat(flux): integrate Gitea and GitHub with Flux (open)

- No review comments.

## #706 docs: flux docs and wiki (open)

- No review comments.

## #707 feat: pulumi stack (open)

- No review comments.
