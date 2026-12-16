# Flux with GitHub

A customer site keeps its deployment repository on GitHub (or any git host Flux can reach). It needs no Gitea and no mirror: Flux polls the repository outbound, so the node needs no inbound route. This page is the commands for that path; the rest (what is in the repository, the chart version, the pull request checks) is on [Deploy with Flux](./Deploy-With-Flux). To try the same thing on your own machine first, see [Flux with a local Gitea](./Flux-With-Local-Gitea).

1. **Make the repository** from the [deployment template](https://github.com/Aridhia-Open-Source/phems-deployment-template): "Use this template" on GitHub. Its `.github/workflows/validate.yml` runs the pull request checks ([Pull request checks](./Deploy-With-Flux#pull-request-checks)).
2. **Make the deployment's age key** and fill in the template ([Set up a deployment](./Deploy-With-Flux#set-up-a-deployment), steps 2 to 4; [Flux secrets](./Flux-Secrets)). Keep the key out of the repository: it goes to `bootstrap/sops/<deployment name>.agekey` in your checkout of the Federated Node repository, where `flux up` finds it.
3. **Make a read token** for the repository: a GitHub fine-grained token with `Contents: read`. Keep it out of the repository.
4. **Install Flux and point it at the deployment**, from the checkout, with kubectl pointing at the node's cluster:

   ```sh
   DEPLOYMENT_REPO_TOKEN=<read token> mise run flux up https://github.com/<owner>/<deployment>
   ```

   `flux up` installs Flux, loads the age key, points Flux at `main` (polled every minute), and waits for the node. `DEPLOYMENT_REPO_USER` (default `flux`) and `DEPLOYMENT_REPO_PATH` (default `./`; use `clusters/<name>` for a repository with one folder per cluster) go in `.flux.env` if they differ. `--login` then signs fncli in as the first user.
5. **Add a project:** commit its Repository entries, NodeSecrets and `projects/<name>/source.yaml` to the repository in a pull request ([Add a project](./Deploy-With-Flux#add-a-project)). `mise run flux project add` is for the local Docker Gitea only.

Sensors are on by default. `fncli start-sensor` edits the Settings resource and refuses on a node Flux manages: change the Setting in the deployment repository instead.
