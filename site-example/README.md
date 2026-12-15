# site-example

What is added to a site repository made from the [public site template](https://github.com/Aridhia-Open-Source/phems-deployment-template) to run the demo project. The template is the only base; nothing here copies it.

- `node-config/`: for a site whose cluster runs the chart's Gitea (`gitea.enabled: true`). The local Flux dev loop turns that Gitea off and uses a Docker one: follow the wiki page Flux Dev Loop there. The demo project's node config (a git provider for the node's Gitea, the trigger and results repositories, the demo dataset, the demo project). Add it to the site repository's `node-config/` by pull request and list `node-config` in its `kustomization.yaml`. Steps: the wiki page Deploy With Flux, "Try the demo project".
- `kind/`: the dev loop's overlay for the kind cluster (the kind registry as the chart source, the dev values, the `fn-dev` HelmRelease). `scripts/site_template.sh DEST` clones the template and lays it over; `mise run flux up` uses it.
