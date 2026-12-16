# Federated Node tooling

The Federated Node is the deployable unit that runs analysis against a site's data. `nexus-api` owns records and rules, Dagster carries out the pipeline, and task pods run the partner-supplied analysis. The shared `fednode` package provides the common settings and command-line entry points used by the node components.

## Configure a node with fncli

[`fncli`](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/tree/dagster-develop/fednode/cli) is the development and demo CLI. It checks the target node (the context file), makes the Gitea repositories and credentials a development node needs, asks the node to run a task and checks what happened. It calls nexus-api and does not write the database directly. The node's own configuration is Kubernetes custom resources that you apply with `kubectl`, and the nexus operator syncs them to nexus-api.

Typical development flow on the Tilt dev cluster. On the local Flux path, `mise run flux project add` replaces the first two lines ([Flux with a local Gitea](./Flux-With-Local-Gitea)):

```bash
fncli gitea setup -f config/gitea.yaml -f config/repositories.yaml   # Gitea repositories and OAuth apps
kubectl apply -f config/gitea.yaml -f config/repositories.yaml   # the operator syncs the node config
mise run project run demo projects/demo/examples/specs/demo.json  # walk one pull request through the pipeline
kubectl delete -f config/repositories.yaml                       # soft-delete the declared resources
```

Applying again changes only what differs. A delete is a soft delete and keeps resources that another project still uses. Secret values are never stored in these files; they refer to Kubernetes Secrets by name. See [Using fncli](./Using-fncli) and [Set up a project](./Set-Up-A-Project) for the file layout and project workflow.

## Shared settings

The API, Dagster and fncli use the same nested settings model. Settings are grouped by concern (for example database, Keycloak, task isolation and git providers), are loaded from the component's supported environment/configuration sources, and are validated before startup. A setting that is not used by a component is not silently accepted as a second configuration path: use the owning component's documented group.

The node target and defaults (the context file) are separate from the node config, so the same config files serve a demo, the end-to-end tests and your own node. The decisions behind this, since replaced by the operator, are recorded in [ADR 0025](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0025-fncli-bootstrap-files-diff-apply-delete.md), [ADR 0026](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0026-apply-is-additive-delete-is-a-soft-delete.md) and [ADR 0027](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0027-bootstrap-files-split-by-stage-of-use.md).

## Database layout

The chart uses one PostgreSQL server but separate databases and roles for nexus-api, Keycloak and Dagster. The component-specific values are configured under `db`, `keycloak.db` and `dagster.postgresql`; the old single `fnDagster.db` setting is not supported. The `*-db-init` hooks create or check the databases and roles, depending on `db.manageRolesAndDatabases`.

For an external PostgreSQL server, provide the administrator secret when the chart manages roles and databases. If a DBA owns them, set `db.manageRolesAndDatabases: false` and provide the component credentials as documented in [Deploy: Core](./Deploy-Core). Never commit database passwords or generated values files.

## Useful references

- [Deploy: Core](./Deploy-Core) for chart installation and database setup.
- [Operations](./Operations) for health checks, upgrades and recovery.
- [fncli README](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/tree/dagster-develop/fednode/cli) for command details.
- [ADR 0039](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/blob/dagster-develop/project/decisions/0039-fednode-shared-package.md) for the shared package boundary.
