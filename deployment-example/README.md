# deployment-example

What is added to a deployment repository made from the [public deployment template](https://github.com/Aridhia-Open-Source/phems-deployment-template) to run the node on the local kind cluster. The template is the only base; nothing here copies it.

- `kind/`: the overlay for the kind cluster (the kind registry as the chart source, the dev values, the `fn-dev` HelmRelease). `mise run flux deployment create ... --overlay deployment-example/kind` lays it over the template. It is not a template for a real site.

The steps are in the wiki page [Flux with a local Gitea](../docs/versions/2.x/docs/Flux-With-Local-Gitea.md).
