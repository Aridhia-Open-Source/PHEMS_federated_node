# Full Flux demo

Follow the wiki's [Flux dev loop](../../docs/versions/2.x/docs/Flux-Dev-Loop.md): it does the same, step by step, with the `mise run flux` tasks.

`demo.sh` and `run-demo.sh` here script that flow, but they are broken for now: `demo.sh` reads `flux/examples/site/node-config/`, which does not exist, and both port-forward a Dagster service named `fn-dev-dagster-webserver` (it is `dagster-webserver`).
