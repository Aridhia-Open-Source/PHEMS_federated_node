# site-example

What is added to a site repository made from the [public site template](https://github.com/Aridhia-Open-Source/phems-deployment-template) to run the dev loop. The demo project itself is added by `mise run flux project add demo <source>`. The template is the only base; nothing here copies it.

- `kind/`: the dev loop's overlay for the kind cluster (the kind registry as the chart source, the dev values, the `fn-dev` HelmRelease). `scripts/site_template.sh <template> DEST [OVERLAY]` lays it over a template; `mise run flux site create ... --overlay site-example/kind` uses it.
