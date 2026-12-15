# Flux with GitHub

A site repository on GitHub (or any git host) needs no Gitea and no mirror. Flux polls it outbound, so the node needs no inbound route. This page is only what is specific to GitHub; the rest is on [Deploy with Flux](./Deploy-With-Flux). To keep the repository in a Gitea on your own machine instead, see [Flux with a local Gitea](./Flux-With-Local-Gitea).

1. Make the repository from the template ([Set up a site](./Deploy-With-Flux#set-up-a-site), step 1). Its `.github/workflows/validate.yml` runs the pull request checks in GitHub ([Pull request checks](./Deploy-With-Flux#pull-request-checks)).
2. Make a read-only token for it (a GitHub fine-grained token with `Contents: read`). Keep it out of the repository.
3. Point Flux at it with the three `flux create` commands of [Set up a site](./Deploy-With-Flux#set-up-a-site), step 4, using that token. If the repository has one folder per cluster, use `--path=clusters/<name>`.

Then go back to [Deploy with Flux](./Deploy-With-Flux#set-up-a-site) at step 5: fill in what the template marks `REPLACE_ME`, and merge the install pull request.
