# Releases Changelog
## Unreleased
- Changed: `fncli project run` works signed in as an administrator: the results pull request is merged with the git host's own credentials, as the trigger pull request already was (it no longer mints a repository token, which only the System user may), and the two token-minting check steps are gone from the demo (`fncli verify-git-secret` stays, System only). It opens its own port-forwards to nexus-api and Dagster when nothing serves those ports, and reaches the Docker Gitea at `localhost:4000` without `GITEA_LOCAL_URL`.
- Docs: the wiki teaches the four-step local path (infrastructure, site, project, run) in Flux with a local Gitea; Flux with GitHub, Behind a proxy and the Flux pages are rewritten for the mise tasks; `MANAGEMENT.md` and `Flux-Dev-Loop` are gone, the repo-root guides point into the wiki.
- Changed: `mise run flux site create <URL> <template> --admin-email <email>` makes a site repository in the Docker Gitea (installed on `main`, own age key, generated first-user password); `flux site use`, `flux site secret set` and `flux up [URL]` follow it. `flux site-install`, `site-secrets`, `sops-key`, `connect` and the `demo-install` branch are gone; `scripts/site_template.sh` takes a template (URL or folder) and an overlay.
- Added: `mise run flux project add <name> <source> [--path] [--ref] [--trigger-repo] [--results-repo]` adds a project to the current Docker Gitea site: its repositories and tokens (`fncli gitea setup --secrets-dir`), Repository resources and encrypted Secrets in `global/`, and a Flux source and Kustomization in `projects/<name>/`. `site-example/node-config/` is gone, and the demo's repositories are `demo-trigger` and `demo-results` everywhere (were `demo-trigger-repo`, `demo-results-repo`).
- Changed: `site-example/` is a `kind/` overlay (values, the kind registry, the `fn-dev` HelmRelease); the public site template is the only base for a site repository. `flux up`, `site-secrets` and `openbao.sh` clone it (`scripts/site_template.sh`), and the CI job checks the template with the overlay. The Deploy with Flux wiki page has a "Try the demo project" section.
- `projects` chart: optional post-install/post-upgrade hook Jobs per database (`dbs.<name>.bootstrap.enabled`, off by default) seed it once and run `fncli gitea setup` for its repositories, so a site needs neither `fncli project seed` nor `fncli gitea setup` by hand; `projects/demo/values.yaml` carries the demo's seed and Gitea config. `fncli` runs in a pod too (service account config, no kubectl-context check, direct in-cluster URLs), and the chart has helm-unittest suites (`projects/chart/tests`, run by `mise run helm tests`).
- **Breaking (dev):** "experiments" are renamed "projects": the `experiments/` directory is `projects/` (chart `projects/chart`, Helm release and namespace `projects`, was `experiments`), `config/experiments/` is `config/projects/`, `fncli experiment` is `fncli project` (`deploy`, `seed`, `setup`, `build`, `run`, `teardown`, `down`; no alias for the old name), `EXPERIMENTS_LOCAL_PORT` is `PROJECTS_LOCAL_PORT`, the kind hostPath `/data/experiments/datasets` is `/data/projects/datasets`, and the wiki page Experiments is Projects. The Dataset and NodeSecret resources of the databases are in namespace `projects`, so `operator.watchNamespaces` and `datasetEgress` in a dev or site values file must say `projects` (and the pod label `projects-postgres`). The immutable Repository `uri` values and the published image names are unchanged. To move an existing dev cluster: `helm uninstall experiments -n experiments`, move `~/.fn/data/experiments` to `~/.fn/data/projects`, then `mise run deploy`.
- The Dagster subchart now has fixed resource names (`dagster.fullnameOverride: dagster`): `dagster-webserver`, `dagster-daemon`, the code server Deployment `dagster-fn` and ServiceAccount `dagster`, whatever the Helm release is called. The in-cluster Postgres Deployment is `postgres` (was `db-internal`; its Service is still `db`). Both recreate their pods on upgrade.
- `scripts/flux.sh` takes `SITE_REPO_PATH` (the folder Flux applies, for repositories with one folder per cluster) and a `site-secrets` action that opens a pull request with the first-user and superuser Secrets encrypted for this cluster's age key; `site-install` takes the cluster, removes the old Flux and release, and runs `up`. It reads `.flux.env` (gitignored) if there is one, so the variables need no `source`.
- `pulumi/bootstrap` also writes the deployment repository's pull request check (`.github/workflows/validate.yml`, `ci/`), an optional per-environment `notifications/` overlay, and takes a `chart_version` input.
- Changed: the version bump workflow takes one version for the chart and the images (`version` and `appVersion` move together, as every release has), commits `nexus/api/pyproject.toml` too, and stops early when the chart is already at that version.
- Changed: `projects/demo/` is a self-contained project (`build/`, `config/`, `database/`, `examples/specs/`, one Kustomization at `./projects/demo`); its trigger files moved from `triggers/examples/` to `projects/demo/examples/specs/`. The dev site's demo repositories are `config/repositories.yaml` (`demo-trigger`, `demo-results`), and the dev flow applies the project with `kubectl kustomize projects/demo/config | flux envsubst | kubectl apply -f -`.
- Changed: the `projects` chart names its database from the release (`<release>-db`, was `db-datasets`), so several releases can share a namespace, and its bootstrap hook only seeds (the Gitea setup is gone: repositories belong to the site).
- Added: results of tasks requested through the task API are delivered too, under `<target_dir>/api/<task id>/`.
- `pulumi/bootstrap` also writes the deployment repository's pull request check (`.github/workflows/validate.yml`, `ci/`), an optional per-environment `notifications/` overlay, and takes a `chart_version` input.
- `pulumi/bootstrap` has a sandbox flavour, adopts an existing deployment repository, checks that existing secrets are kept, and its templates reconcile every minute; the sandbox leaves out the demo project, which the demo adds with `mise run flux project add`.
- Docs branch previews include the code the code-docs pages read.
- Docs branch previews include the code the code-docs pages read; the code docs sample pages are back, with the Dagster code now generated from `engine/`.
- Changed: the Dagster code location folder is `engine/` (was `dagster/`).
- Changed: `engine/` holds one folder per Dagster code location under `codelocs/` (`codelocs/core`, module `codelocs.core`, was `app.definitions`), the helpers they share in `lib/` and the tests in `tests/`.
- Changed: the Dagster code location folder is `engine/` (was `engine/`).
- The e2e suites can run on a node deployed through Flux and a local Gitea site repository (`E2E_DEPLOY=flux`, `scripts/e2e_flux.sh`); `flux/examples/demo.sh` shares its site-repository steps (`scripts/flux_site_lib.sh`).
- `site-example/values.yaml` sets the sensor interval under `fnDagster.sensors.defaults`.
- The Dagster code server waits until its database role can log in: the role's db-init job is a post-install hook, and a code server that started first never loaded its definitions (a Flux install does not restart the pods afterwards).
- Git token expiry from nexus-api (UTC, no offset) is read as UTC: Dagster's git sessions compared it with an aware time and every ingest tick failed.
- The projects chart's Postgres serves TLS with a self-signed certificate, as dataset connections now require.
- The experiments chart's Postgres serves TLS with a self-signed certificate, as dataset connections now require.
- The pipeline and user routes are checked by Cedar instead of role checks in code (ADR 0037):
  - New verb `pipeline` (rule `*.pipeline.system`, held by System): Dagster's pull request, task and result writes, run resources and git token mints check it on the project or the repository. Admins and users are refused with a 409 (was 403), and `manage` on a record no longer gives it.
  - `GET /global/users` is `read` on Global; `POST /global/users` is the new verb `enrol` (rule `global.enrol.all`, held by Administrator); making an Administrator needs `manage` on Global, which only SuperUser has. The Operator role can no longer list or add users.
- Node roles renamed: `Dagster` is `System` (group `/roles/system`) and `Service` is `Operator` (group `/roles/operator`), in Keycloak's realm, kc-init, nexus-api, the Cedar rules, the shared Keycloak client and the docs.
- Sensors are switched by node settings, and nexus-api no longer calls Dagster:
  - New `/global/settings` (any JSON value by name; admins, the operator and Dagster read). A setting belongs to a setting group, its name before the first dot (`sensor`, `results`, `tasks`, or a custom one from `/global/settings/groups`), and access is checked on the group with grants: `operate` switches a setting (`enabled`) and changes its value, `write` adds or removes settings, `manage` grants. The operator changes every group, an administrator only with a grant. A disabled setting is unset for the services that read it. `/dagster/sensors` and nexus-api's `SERVICES_DAGSTER_URI` are removed.
  - Each sensor has the setting `sensor.<name>` = `{}`; its `enabled` flag is the switch. The always-on Dagster sensor `settings_sync` creates the setting of each sensor that has none (`POST /global/settings`, enabled as the chart's `fnDagster.sensors` says) and starts or stops each sensor to match; the chart seeds no sensor rows. Intervals are not settings: `fnDagster.sensors.defaults.minIntervalSeconds`, or a sensor's own entry under `fnDagster.sensors.sensors`, is read when the code location loads (`SENSORS_CONFIG`), with no call to nexus-api and no code-location reload. `fnDagster.sensors.minIntervalSeconds` is replaced by `defaults`.
  - `GET /global/settings` takes `?group=<name>`; `POST /global/settings` creates a setting (409 if it exists). The setting group routes move from `/global/setting-groups` to `/global/settings/groups`. Dagster may write the `sensor` group (the Cedar rule `setting.write.sensor`).
  - New CRD `Setting`: the operator writes the setting it names: `spec.value` (any JSON) and `spec.enabled`, each optional and applied when set, so GitOps can switch any setting, sensors included. `PUT /global/settings/<name>` takes `enabled` alone for a setting that exists (a new one still needs a value); the operator's next apply wins over a change made through the API.
  - The code server runs `dagster code-server start`; `fncli start-sensor` / `stop-sensor` write the settings and wait for Dagster.
- The database URL escapes the user name and password, and every database connection requires TLS: nexus-api, Dagster, Keycloak, the db-init jobs and dataset connections. `db.enforceSSL` and `DATABASE_SSL` are removed. The dev database serves a self-signed certificate.
- `projects` chart: optional post-install/post-upgrade hook Jobs per database (`dbs.<name>.bootstrap.enabled`, off by default) seed it once and run `fncli gitea setup` for its repositories, so a site needs neither `fncli project seed` nor `fncli gitea setup` by hand; `projects/demo/values.yaml` carries the demo's seed and Gitea config. `fncli` runs in a pod too (service account config, no kubectl-context check, direct in-cluster URLs), and the chart has helm-unittest suites (`projects/chart/tests`, run by `mise run helm tests`).
- **Breaking (dev):** "experiments" are renamed "projects": the `experiments/` directory is `projects/` (chart `projects/chart`, Helm release and namespace `projects`, was `experiments`), `config/experiments/` is `config/projects/`, `fncli experiment` is `fncli project` (`deploy`, `seed`, `setup`, `build`, `run`, `teardown`, `down`; no alias for the old name), `EXPERIMENTS_LOCAL_PORT` is `PROJECTS_LOCAL_PORT`, the kind hostPath `/data/experiments/datasets` is `/data/projects/datasets`, and the wiki page Experiments is Projects. The Dataset and NodeSecret resources of the databases are in namespace `projects`, so `operator.watchNamespaces` and `datasetEgress` in a dev or site values file must say `projects` (and the pod label `projects-postgres`). The immutable Repository `uri` values and the published image names are unchanged. To move an existing dev cluster: `helm uninstall experiments -n experiments`, move `~/.fn/data/experiments` to `~/.fn/data/projects`, then `mise run deploy`.
- The Dagster subchart now has fixed resource names (`dagster.fullnameOverride: dagster`): `dagster-webserver`, `dagster-daemon`, the code server Deployment `dagster-fn` and ServiceAccount `dagster`, whatever the Helm release is called. The in-cluster Postgres Deployment is `postgres` (was `db-internal`; its Service is still `db`). Both recreate their pods on upgrade.
- `scripts/flux.sh` takes `SITE_REPO_PATH` (the folder Flux applies, for repositories with one folder per cluster) and a `site-secrets` action that opens a pull request with the first-user and superuser Secrets encrypted for this cluster's age key; `site-install` takes the cluster, removes the old Flux and release, and runs `up`. It reads `.flux.env` (gitignored) if there is one, so the variables need no `source`.
- Sensors are switched by node settings, and nexus-api no longer calls Dagster:
  - New `/global/settings` (any JSON value by name; admins, the operator and Dagster read). A setting belongs to a setting group, its name before the first dot (`sensor`, `results`, `tasks`, or a custom one from `/global/settings/groups`), and access is checked on the group with grants: `operate` switches a setting (`enabled`) and changes its value, `write` adds or removes settings, `manage` grants. The operator changes every group, an administrator only with a grant. A disabled setting is unset for the services that read it. `/dagster/sensors` and nexus-api's `SERVICES_DAGSTER_URI` are removed.
  - Each sensor has the setting `sensor.<name>` = `{}`; its `enabled` flag is the switch. A sensor has a setting row only when the operator or a node admin overrides it. The always-on Dagster sensor `settings_sync` starts or stops each sensor to match its row, or the chart's `fnDagster.sensors` default when it has none; Dagster only reads settings and creates no rows, and the chart seeds none. Intervals are not settings: `fnDagster.sensors.defaults.minIntervalSeconds`, or a sensor's own entry under `fnDagster.sensors.sensors`, is read when the code location loads (`SENSORS_CONFIG`), with no call to nexus-api and no code-location reload. `fnDagster.sensors.minIntervalSeconds` is replaced by `defaults`.
  - `GET /global/settings` takes `?group=<name>`; `POST /global/settings` creates a setting (409 if it exists). The setting group routes move from `/global/setting-groups` to `/global/settings/groups`.
  - New CRD `Setting`: the operator writes the setting it names.
  - Each sensor has the setting `sensor.<name>` = `{}`; its `enabled` flag is the switch. The always-on Dagster sensor `settings_sync` creates the setting of each sensor that has none (`POST /global/settings`, enabled as the chart's `fnDagster.sensors` says) and starts or stops each sensor to match; the chart seeds no sensor rows. Intervals are not settings: `fnDagster.sensors.defaults.minIntervalSeconds`, or a sensor's own entry under `fnDagster.sensors.sensors`, is read when the code location loads (`SENSORS_CONFIG`), with no call to nexus-api and no code-location reload. `fnDagster.sensors.minIntervalSeconds` is replaced by `defaults`.
  - `GET /global/settings` takes `?group=<name>`; `POST /global/settings` creates a setting (409 if it exists). The setting group routes move from `/global/setting-groups` to `/global/settings/groups`. Dagster may write the `sensor` group (the Cedar rule `setting.write.sensor`).
  - New CRD `Setting`: the operator writes the setting it names: `spec.value` (any JSON) and `spec.enabled`, each optional and applied when set, so GitOps can switch any setting, sensors included. `PUT /global/settings/<name>` takes `enabled` alone for a setting that exists (a new one still needs a value); the operator's next apply wins over a change made through the API.
  - The code server runs `dagster code-server start`; `fncli start-sensor` / `stop-sensor` write the settings and wait for Dagster.
- The database URL escapes the user name and password, and every database connection requires TLS: nexus-api, Dagster, Keycloak, the db-init jobs and dataset connections. `db.enforceSSL` and `DATABASE_SSL` are removed. The dev database serves a self-signed certificate.
- The nexus-ui image job in the build workflow can write packages again: it had no `packages: write` permission, so its push to ghcr was denied and the chart was not published.
- The docs site builds generated Python code docs (mkdocstrings, "Code docs" section) from the docstrings of `fednode`, `nexus/api` and `dagster`.
- Users created with `POST /global/users` join the Keycloak group of their node role (`/roles/users`, `/roles/admins`, ...), so grants to the group reach them; before, they only got the realm role.
- `site-example/notifications/` (optional): Flux reports each node reconcile as a commit status on the site repository; `ci/validate.sh` builds it too.
- Keycloak, nexus-api, Dagster and git provider clients are sessions that sign in and refresh their own access token (`fednode.http.BaseSession`, once on a 401), and nexus-api, Dagster and fncli build each client once instead of per request. Git provider tokens are kept in the repository's secret as before (`SecretTokenStore`) and are minted again when the provider refuses one. `keycloak.tokenCacheSeconds` is removed from the chart; `OAuthAdapter`, `BackendAdapter` and `PasswordFileAdapter` are replaced by `BackendSession`.
- Added operator documentation for OIDC authentication, Keycloak roles, system accounts and token handling.
- Added the shared FedNode package and fncli operator documentation, including the per-component PostgreSQL configuration.
- nexus-api layout, no API changes: routers grouped by URL scope (`app/routers/globals/`, `app/routers/projects/`); the catch-all `app/helpers/` split by area (`app/clients/`, `app/repos/`, `app/tasks/`, `app/rules/`, `app/database/`, `app/health/`); unused code removed. The repo map in `AGENTS.md` lists the new layout.
- CI now selects checks by changed area, keeps a required `ci-ok` result for pull requests and merge queues, and publishes branch documentation previews.
- Node config from git, applied by the nexus operator ([#700](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/700), ADR 0032, wiki pages Node-Config and Node-Secrets):
  - New `nexus/operator` (Kopf), image `nexus_operator`, off by default (`operator.enabled`). It runs in its own namespace, `fn-operator` (`global.namespaces.operator`), and logs in as the Keycloak user `fn-operator`, whose password the rotation job rotates.
  - CRDs `GitProvider`, `NodeSecret`, `Repository`, `Dataset`, `Project` (`fn.aridhia.com/v1alpha1`) in the chart's `crds/`; a pre-upgrade hook applies them on every `helm upgrade`.
  - `nodeConfig` values render as those resources. The operator creates, updates and soft-deletes the records in nexus-api, never forced: a record still in use stays, with the reason in the resource's status.
  - A `NodeSecret` names a Kubernetes Secret in its own namespace (`fromSecret` or `values.<KEY>.secretKeyRef`); rotated values are picked up every `operator.syncIntervalSeconds`.
  - Turning the operator off or `helm uninstall` strips its finalizers first, so the nexus-api records stay.
  - fncli no longer sets up node config: `fncli apply`, `diff` and `delete` are gone; dev uses `kubectl apply -f config/`, and `fncli gitea setup -f FILE` makes the Gitea repositories and Secrets a file needs.
  - `nexus/client`, the nexus-api client shared by Dagster, fncli and the operator, moves out of `engine`.
- The nexus operator owns its records through grants ([#697](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/697), ADR 0037):
  - Records the operator creates are managed by `/roles/operator`; a UI or API edit of one is a 409, so config changes go through git.
  - Every node config entry (and CRD) takes `access: [{group: /full/keycloak/path, relation: read}]`; the operator reconciles it into group grants and removes only the ones it added.
  - `nexus/client` gets `get_grants`, `add_grant` and `delete_grant`.
- **Breaking (chart):** the chart no longer copies Secrets between namespaces (`copy-secrets.yaml` and Helm `lookup` are gone), so secret values stay out of the release history and a rotation needs no `helm upgrade`. Each Secret goes in the namespace that reads it: the first user and a named `customCA.secretName` in the Keycloak namespace too, the cert-manager Azure DNS secret in the cert-manager namespace. `global.createNamespaces: false` (default `true`) leaves the keycloak, tasks and cert-manager namespaces to you, so those Secrets can go in before install; the chart's namespaces are now kept when it is turned off. `mise run deploy` creates them and passes the dev CA as `customCA.pem`; an existing dev release needs `mise run teardown` once ([#717](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/717))
- Secrets from a vault through External Secrets, as an opt-in alternative to SOPS: the site repository switches between `secrets/sops` and `secrets/vault` in one line, and `secrets/vault` fills `keycloak-first-user` from Azure Key Vault with workload identity; `mise run openbao up|status|down` runs the same files against OpenBao on the dev cluster ([#703](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/703), ADR 0031)
- Docs for deploying a site with Flux: wiki pages Deploy-With-Flux, Flux-Secrets and Flux-Dev-Loop (replacing GitOps-Delivery), and a README section ([#706](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/706), ADR 0031)
- Pull request checks for a site repository on GitHub Actions, Azure DevOps and Gitea Actions: `site-example/ci/validate.sh` runs kustomize build, `helm template` of the pinned chart with the site's values, and fails on unencrypted SOPS files; `site-example/renovate.json` opens chart version bumps ([#726](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/726), ADR 0031)
- SOPS-encrypted Secrets in the site repository, decrypted by Flux with an age key; `mise run flux sops-key` makes the key and loads it, `mise run flux up` encrypts the `site-example` Secret with it ([#725](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/725), ADR 0031)
- Flux delivers the node from a site repository in the cluster's Gitea: `site-example/` is the template, `mise run build`, `mise run flux up|status|down` runs it on the dev cluster ([#691](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/691), ADR 0031)
- Run behind a TLS-intercepting proxy, or with a private CA ([#652](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/652), ADR 0033, `PROXY_CA_SETUP.md`):
  - `mise run configure` replaces `mise run init-conf`. Every run creates `.dev.env` and `dev.values.yaml` from the examples if they are missing; it no longer asks for the first Keycloak user, which `.dev.env.example` now sets to `admin@fn.local` / `admin`. `--proxy[=URL]` (no value: `HTTPS_PROXY`) and `--ca-cert[=FILE]` (no value: the system CA bundle; alone: a private CA, no proxy) check the proxy and CA, then set up Docker and the tooling; `--no-proxy` and `--no-ca` remove them, and a run that changes one keeps the other. `--devcontainer` is what the dev container runs before its image build. It replaces `scripts/setup-proxy-ca.sh`.
  - The checks run before anything is written: the CA bundle is PEM, and with a proxy, `registry-1.docker.io`, `pypi.org` and `github.com` verify through it.
  - It writes only gitignored, generated files: `.generated.env` (`CUSTOM_CA_FILE`, the proxy and CA-bundle variables) and `k8s/federated-node/generated.values.yaml` (the chart's `proxy.*` and `customCA`). They load first, so `.dev.env` and `dev.values.yaml` win.
  - Image builds get the CA as the BuildKit secret `proxy_ca`; the dev container trusts it.
  - A `CUSTOM_CA_FILE` set by hand in `.dev.env` no longer reaches the pods: use `mise run configure --ca-cert=FILE`.
  - Chart: `proxy.*` (the proxy for the pods that call out) and `customCA` (a CA Secret added to the system trust of nexus-api, the Dagster code server and run pods, and Keycloak).
  - The dev container is built from `.devcontainer/Dockerfile` and trusts the CA; `mise run devcontainer-check` builds and starts it without VS Code.
  - mitmproxy tests: `scripts/proxy-sim.sh` (dev container, image builds, pulls) and `scripts/proxy-sim-sensors.sh` (the pull request pipeline).
- The nexus operator's NodeSecrets read Kubernetes Secrets made by SOPS or External Secrets, with no secret value in status, events or logs ([#698](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/698)):
  - A missing key, a Secret with no keys yet, a refused read (403) or non-UTF-8 data sets a status message and retries.
  - Chart: `operator.sourceSecrets` limits the operator to those Secrets plus the ones `nodeConfig.secrets` names; empty (the default) allows any Secret in a watched namespace. Set it in production.
- nexus-api tests run on pytest-xdist workers, each with its own Postgres database ([#727](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/727)); `NEXUS_TEST_WORKERS=0` runs them serially
- CI runs only the jobs a PR's changed files need, adds a `ci-ok` check to require instead of the individual jobs, and runs tests in the merge queue; images, the chart and the summary publish only from trunk pushes, tags and manual runs ([#729](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/729)); `actions-sandbox` is a throwaway branch that behaves like a trunk branch for testing these changes, reset from dagster-develop on every push to it
- Dagster reads its Keycloak password from a mounted file at every login, so a credential rotation needs no pod restart
- Removed unused nexus-api code: five `Task` methods, two exceptions, two `Keycloak` methods, `GitRepositoryMixin.check_connection` and the `ENABLE_IMAGE_WHITELIST` setting
- Removed the dataset catalogue and dictionaries: the `catalogue` and `dictionaries` fields on dataset create and update, their tables, the UI fields and the Dagster models
- nexus-api helpers are grouped by area: `app/clients/`, `app/rules/` and `app/database/`, and `const.py` is split (`build_sql_uri` to `app/database/uri.py`)
- nexus-api's `app/tasks/` is gone: a task's pinned configuration and launch rules are methods of the `Task` model, a run's Secret and ConfigMap are `RunResources` in `app/helpers/run_resources.py`, the spec file match is `ProjectTriggerRepository.spec_files`, and the CPU and memory checks are the `TaskCompute` model in `fednode`, shared with Dagster
- nexus-api's `app/repos/` is gone: pull request storage and fan-out are `PullRequest.store`, `TriggerRepository.ingest` and `ProjectTriggerRepository.create_triggers`, the token checks are `GitRepositoryMixin.require_token_allowed` and `require_token_allowed` on the project resources, and `mint_token` and the directory helpers are `app/helpers/git.py`
- The check that a results directory is not a watched directory compares only the project's own trigger and results resources (`Project.check_results_dir_not_watched`); another project may watch where this one writes
- nexus-api answers a request body or parameter that does not fit the endpoint (a wrong type, a missing field, `page=0`, a body that is not an object) and a name Kubernetes would refuse with a `422`, where it answered `400`; a body that is not JSON stays a `400`. `KeycloakError` and `KubernetesError` are `fednode` client errors (`ClientError`) with the same status codes and messages, `app/clients/kubernetes.py` and `kubernetes_names.py` are gone (use `fednode.clients.kubernetes`), and so are `JsonObjectBodyMiddleware` and the unused top-level copies of the router modules
- The dataset, secret, trigger repository, pull request, user, password reset and Dagster sensor endpoints that read their body as a free-form object now have request models, so every bad field is a `422`, where it was a `400`: an unknown field is refused on all of them except dataset create, an empty `PATCH` stays a `400`, and `project_id`, `username` and `password` on a dataset and `project_id`, `watch_dir` and `base_branch` on a trigger repository keep their explaining message. A Kubernetes error body without `details` (a typical `403` or `404`) keeps its status instead of failing with a `500`
- The project, project dataset and secret, task, result and delivery endpoints that read their body as a free-form object now have request models, so every bad field is a `422`, where it was a `400`: an unknown field is refused, and an empty `PATCH` stays a `400`. A secret label that is not a store name, a repository path that is not `owner/name`, an unknown git provider type, a bad `merged_at` or result step, and a task spec that does not validate are `422` too. `PUT` of a project dataset or secret still takes no body. A bad `step` or `state` query parameter, a git provider `uri` and `api_uri`, and what `POST /tasks` checks against the node (the name, the image, the dataset) stay `400`
- Creating a task takes `compute` (requests and limits of cpu and memory, as in a pull request spec file) in place of `resources`. It is checked against the node's maximum and default limits, and kept on the task's spec
- nexus-api catches `KubernetesError` (`fednode.clients.kubernetes`) where it caught the Kubernetes client's `ApiException`, and the Kubernetes secret store is `fednode.clients.kubernetes.secret_store` (`app/helpers/secret_store.py` only picks it). A cluster error that is not a `404` or a `409` on a run's Secret or ConfigMap, or on reading a dataset's or repository's secret, answers with the cluster's status, where it answered `500`; a failed secret clear or move is still a `400`
- nexus-api helpers are grouped by area: `app/clients/`, `app/repos/`, `app/tasks/`, `app/rules/` and `app/database/`, and `const.py` is split (task limits to `app/tasks/limits.py`, `build_sql_uri` to `app/database/uri.py`)
- nexus-api verifies Keycloak access tokens itself, against the realm's cached keys, instead of asking Keycloak on every request ([#686](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/686), ADR 0035):
  - `/login` and `/refresh_token` return `{"token": <access token>, "refresh_token": ...}`. Send the access token as the Bearer; refresh tokens are no longer accepted there. Access tokens live 5 minutes: nexus-ui refreshes them, Dagster and fncli log in again on a 401.
  - A caller holds exactly one node role (SuperUser, Administrator, Service, Users, Dagster), or gets a 401. `POST /global/users` creates Users, or an Administrator when the SuperUser asks.
  - Keycloak issues tokens for its address on the node's host (`KC_HOSTNAME=https://<host>/keycloak`); nexus-api gets it as `SERVICES_KEYCLOAK_ISSUER` and fetches the keys from the in-cluster Keycloak.
  - Tokens are accepted from the Keycloak client and from any client in the chart's `nexus.api.allowedClients` (`SERVICES_KEYCLOAK_ALLOWED_CLIENTS`, for the operator's and Dagster's own clients).
  - The global client no longer uses Keycloak Authorization Services (removed from `realms.json`; no realm migration for existing realms).
- kc-init (keycloak-realm-init) makes its Keycloak calls through fednode's Keycloak admin client, with its timeouts and 429 retry, and its realm migrations are one baseline (`fn_realm_version` 1): a realm set up by an earlier version reports itself up to date, so recreate it.
- Grants on projects and global records, recorded but not yet enforced ([#684](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/684), ADR 0037):
  - New tables `grants` (read, assign, execute, operate, write, manage, for a user or a group, optional expiry) and `policy_versions`, in the baseline migration.
  - Records say `created_by` instead of `owner`; Creating one gives the creator `manage` on it (the operator's go to group `/roles/operator`); deleting it deletes its grants.
  - `GET/POST/DELETE <record path>/grants` on projects, datasets, git providers, secrets, trigger and results repositories: only a `manage` holder or the SuperUser changes them, and the owner's `manage` grant stays. `PUT <record path>/owner` lets the SuperUser claim a record or re-assign it.
- The Cedar access engine, not yet called from the routes ([#687](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/687), ADR 0037):
  - `nexus/api/authz/`: `policies.cedar` (the standard rules: grants, admins and the operator create global records, admins read and assign any global record, Dagster reads everything, SuperUser skips grants, no tasks on a revoked dataset), `schema.cedarschema` and `cases.yaml` (allow and deny cases run in pytest).
  - nexus-api refuses to start if the policies fail the schema, and records each new policy hash in `policy_versions`.
  - Grant changes are checked by Cedar's `manage` action instead of Python.
- Write routes enforce grants through Cedar ([#685](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/685), ADR 0037):
  - Every POST, PUT, PATCH and DELETE route declares an `Access` check; nexus-api refuses to start if one has none. A deny is a 409 naming the record's owner.
  - Creating a global record or a project needs `write` on `Global` (admins and the operator). Changing or deleting one needs `write` on it. A project's resources need `write` on the project; turning the project, or its dataset, trigger or results repository assignments, on or off (and backfill) needs only `operate`. Assigning and unassigning also need `assign` on the global record (admins have it on every one).
  - `revoked` is a plain `write`, no longer an admin role check.
  - Tasks from the API need `execute` on the project and on the task's dataset; nobody, the SuperUser included, runs a task on a revoked dataset. Retry, cancel, approve and block need `write` on the project.
  - Dagster may write only its pipeline state (the system-only routes). `POST /global/users` and the sensor switches need an admin role. fncli applies node files and sets state as the first admin.
- Read routes and lists enforce grants too ([#688](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/688), ADR 0037): every GET checks `read` on its record, and lists show only what the caller may read (admins see every global record, the SuperUser everything).
- Auth docs ([#689](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/pull/689)): wiki pages [Sign-in and roles](docs/versions/2.x/docs/Sign-In-And-Roles.md), [Granting access](docs/versions/2.x/docs/Granting-Access.md) and [Auth setup](docs/versions/2.x/docs/Auth-Setup.md), and an Access section in the README.

## 1.17.0
- Fix volume mount path for AWS EBS storage job in task controller
- Add storage mount options configuration to task controller

## 1.16.0
- Add task storage PV parameter to configure mount options

## 1.15.0
- Make image whitelisting optional and off by default

## 1.14.0
- Add task controller Helm chart option for configuring azure storage provisioner

## 1.13.0
- Add Helm chart option for configuring azure storage provisioner

## 1.12.0

### Bugfixes

- Containers without a tag sometimes cause infinite loops due to faulty regex. [#310](https://github.com/Aridhia-Open-Source/PHEMS_federated_node/issues/310)

## 1.11.0
- Added a flag for conditional automatic results returns for tasks triggered by the API, `federatedNode.allow_delivery_api`. Defaults to `false`.

## 1.10.0
- Improved API error handling involving k8s library errors

### Bugfixes
- Fixed the containers add query check, which was incorrectly referring to the same field
- Added validation for task name missing or empty string
- Fixed an error within the registry endpoint due to an un-initialized variable

## 1.9.0
- Added a dataset link to a repo, so that on outbound connection mode, the CRD applied from a repository, will be associated with the dataset
- Added a write_schema field on db and api for dataset. This will be passed to the task as env var `WRITE_SCHEMA`.

  The existing database `schema` value will be passed as `CDM_SCHEMA` to the task env var
- Added `db.enforceSSL` to enforce ssl connection to the postgres db for the backend (not data sources)

## 1.8.0
- **BREAKING CHANGE**: Migration from nginx-ingress to the gateway api based controller, traefik. This will need manual intervention. See the [gateway-api-installer.sh](./scripts/gateway-api-installer.sh) script to one-step setup. If not, the chart will let you know some components are missing and provide instructions.

## 1.7.1

### Bugfixes
- Fixed an issue with the `setup_realm` script which now ignores certain failed login attempts (after successful resets) and will retry at any kc pods restarts.
- Fixed an issue with migrate docker secret job which was exiting on missing secrets. Also login failures cause from the other bugfix

## 1.7.0
- Upgraded Keycloak to version 26.4
- Changed the init realm daemonset to a deployment, as it behaves like a controller for keycloak
- Changed token exchange API body to not include `subject_token_type`
- Made use of bootsrap user for the `keycloak-realm-init` daemonset to not share credentials
- Updated keycloak-role to monitor statefulsets in its namespace to allow a better performance on the `keycloak-realm-init`
- `regcred-migration` job has its max retries increased to 10. Also got post-* hooks set to delay its start as long as possible

## 1.6.0
- Docker images' sha/digest supported on top of tags for a more precise snapshot in history.
- Added a `/refresh-token` endpoint so that a token can be renewed. This is successful only with tokens that are not expired. Ideally, every 29 days (default expiration is 30) this endpoint is pinged either manually, or automated. This response body is the same as `/login`.
- Added a new endpoint `/delivery-secret` to update the results delivery credentials in case the Task Controller is deployed with it.

## 1.5.0
- Prefixed cluster-wide resources with the release name (unique by helm standards). Moved unnecessarily cluster-wide resources to namespaced ones
- Added the option to setup an initial user to avoid using the backend credentials. To set it up, the following section in the values file has been added:
    ```yaml
    firstUserSecret:
        name:
        passKey:
        firstName:
        lastName:
        email:
    ```
    Where a secret needs to be created in the helm chart base namespace. The `name` should be the secret name.
    The `passKey` is the secret's key that holds the password for the user. The rest of the fields are optional, but it is advisable to set them.

## 1.4.0
- Added a dedicated Cluster Role for keycloak init daemonset

### Bugfixes
- Fixed an intermittent issue with authentication post helm upgrades.
- Removed unnecessary jobs for keycloak credentials reset.
- Changed `keycloak-realm-init` to a DaemonSet so it will run automatically at cluster restart.
- Fixed an issue with admins not being able to get results regardless of review status

## 1.3.0
- Upgraded all python images to use `python:3.13-slim`
- Upgraded alpine image to 3.22
- Added a `taskReview` flag on the values to enable task results review before being released. Set to `false` by default.
- Results can also be delivered automatically after bein g triggered by the API call directly. The `/tasks/<id>/results` endpoint will still work.

## 1.2.0
- Added two `DELETE` enpoints for datasets and registries. Using them will remove related k8s secrets, and DB entries. In the case of datasets, dictionaries and catalogues. For registries, all related containers added either manually of via sync (manual or scheduled).
- Added support for AWS EFS persistent volume through the csi driver `efs.csi.aws.com`
    To configure it, set in the values file:
    ```yaml
    storage:
    aws:
        fileSystemId: <your EFS system ID>
        accessPointId: <Optional, access point id for better permission and isolation management in the EFS>
    ```

- Removed the option to provide db credentials in plaintext on the values file (which wasn't actively used, but it might have been misleading)

### Security
- Added the following headers to nginx:
    - `strict-transport-security`
    - `content-security-policy`
    - `referrer-policy`
    - `permission-policy`
    - `x-content-type-options`
    - `cors-allow-origin` (list of allowed hosts can be set via `.integrations.domains` in the values file. Defaults to `self`)

## 1.1.0
- Results are now delivered as a `zip` file.
- Added a `PATCH` endpoint for `/registries` so it's easier to update credentials
- Added the `active` field for registries, so outdated ones can be safely deactivated
- `db_query` field for `/tasks` POST is now optional, and its related env variables are not set if not provided
- `CONNECTION_STRING` is a new env var passed to the task pod containing info about DB connection
- The `fetch-data` init pod is conditional to the `db_query` field
- `cert-manager`'s Certificate now supports `rotationPolicy` via the `certs.rotationPolicy` field. Defaults to `Never`. The other value supported is `Always`.

### Bugfixes
- The secret for the cert manager are now automatically copied to the appropriate namespace.

## 1.0.0
- Added the Federated Node Task Controller as a chart dependency. This can be installed by setting `outboundMode` to true on the values file. By default, it won't be installed.
- Some jobs will be cleaned before and after an upgrade.
- Fixed issues with rendering nfs templates due to an extra `-`
- Multiple database engines now supported:
    - MS SQL
    - Postgres
    - MariaDB
    - MySQL
    - OracleDB
- Tasks do not need to fetch data themselves. The node will do so and mount a file called `input.csv` as default. This can be specified by the `inputs` field in the `/tasks` request. Where it will have the following format:
    ```json
    {
        "file_name": "file_path"
    }
    ```

### Bugfixes
- Issue with new user fixed due to a format mismatch

## 0.11.0
- Changed the way data is fetched from datasets, now the FN will gather it in a `csv` file and mount it to the analytics pod.
- The dataset now has an optional `schema` field, mostly for MS SQL services.
- The POST `tasks` endpoint now uses `db_query` as a new field. This is a json object with `query` and `dialect` as properties.
- POST `tasks` uses the `input` field to set where the fetched data csv file should be called and where it should be mounted. The format will be
    ```json
    {
        "file_name": "path_to_mount"
    }
    ```
- DB credentials are not passed to the task's pod anymore
- Replaced the keycloak-credential-refresh job with a re-setter one.
- Added a new value, `create_db_deployment`, only for local deployments. Defaults to `false`
- Added a weight on the nginx namespace template, as new installation might complain
- The datasets are now strictly linked to the `token_transfer` request body. A non-admin user can only trigger a task by providing the project-name they have been approved for. This will avoid inconsistencies with names and ids.
- The alpine helper image now has the same tag as the backend.

### Bugfixes
- Fixed an issue with the result cleaner where the volume mounted would include too much

## 0.10.0
**With this update, if using nginx, you will need to update your dns record to the new ingress' IP**

- Added `cert-manager` to handle SSL renewal. Set `cert-manager.enabled` in the values file to `true`.

    An example of configuration on AKS would be:
    ```yaml
    cert-manager:
        enabled: true
    certs:
        azure:
            configmap: azuredns-config
            secretName: azuredns-secret
    ```
    If not needed leave `cert-manager` and `certs` out of the values file.
- nginx is explicitly set to off. To enable it, set `ingress-nginx.enabled: true` in your values file.
- Restructured the way nginx is configured. Most of the settings were migrated to the root level from `ingress`. In detail:
    - `ingress.on_aks` moved to `on_aks`
    - `ingress.on_eks` moved to `on_eks`
    - `ingress.host` moved to `host`
    - `ingress.tls.secretName` moved to `tls.secretName`
    - `ingress.whitelist.*` moved to `whitelist.*`
    - `ingress.blacklist.*` moved to `blacklist.*`

- on AKS-based deployments would need to add:
    ```yaml
    ingress-nginx:
        controller:
            service:
                externalTrafficPolicy: Local
    ```
- nginx namespace is now defined in `ingress-nginx.namespaceOverride`
- Added the `/tasks/<task_id>/logs` to fetch a task pod's logs.
- Task's pods will not have service account tokens mounted

### Security
- Updated the nginx version to `1.12.1` to address a vulnerability

## 0.9.0
- Added a test suite for the helm chart. This can be simply run with `helm test federatednode`
- __smoketests__ can be also run if the values file contains
    ```yaml
    smoketests: true
    ```
    __Warning__ this will add and then remove the test data from keycloak and the db. It will not be enabled by default.

### Bugfixes
- Fixed a deployment issue issue with first-time installations where on azure storage, the results folder should exist already. Now this is done by the backend's initcontainer.
- Fixed a deployment issue where ingresses were not updated or deleted during upgrades
- Fixed a deployment issue when using azure storage accounts, the secret containing auth credentials is missing on the tasks namespace. This led tasks to fail to start.
- Fixed a bug where tasks always have a fixed creation date, depending on server start. That caused some of them to be deemed expired.

## 0.8.0
- Added Container and Registry management:
    - /containers
        - POST
        - GET
        - GET /id
        - PATCH /id
        - POST /sync
    - /registries
        - POST
        - GET
        - GET /id
- Removed `regcred` automatic generation, as deployments in the helm chart are all public
- Removed `registries-list.json` which was a sibling process to the `regcred`
- In the values file, the `registries` key is deprecated.

## 0.7.2
### Bugfixes
- Fixed an issue with the `needs_to_reset_password` field not being set correctly
- Fixed an issue with the reset password process where sometimes the users were incorrectly not found

## 0.7.1
### Bugfixes
- Fixed an issue with emails not being parsed correctly when special characters are included

## 0.7.0
- Added POST, GET `/users` admin-only endpoints to perform user management, and PUT `/users/reset-password` to allow users to reset their own credentials.

- Updated `jinja` and `pyjwt` dependencies due to vulnerablities found.

## 0.6.0
- Pods are now running as non-root users

- POST `/tasks` now accepts the outputs field to dynamically mount a volume so that results can be fetched correctly. If no value is provided, the default location of `/mnt/data/` will be used.

- Added PATCH /datasets/<id> endpoints, so existing datasets can be amended, or a dictionary added to them.

## 0.5.1
### Bugfixes
- Fixed an issue with TLS termination on nginx, as the two ingress order was not respected. This caused the ssl secret to be ignored as the nginx controller takes the oldest deployed ingress with the same host as valid config. In some cases `keycloak` ingress was deployed first, and by not having a secret reference, nginx would apply the k8s default cert.

## 0.5.0

- First OpenSource version!

## 0.0.8

- Added the capability to use a dataset name as an alternative to their ids

### Bugfixes

- An issue with the ingress with the path type being migrated from `Prefix` to `ImplementationSpecific`


## 0.0.7

- Helm chart values `acrs` moved to `registries`

### Bugfixes

- Fixed some issues with deploying the helm chart not respecting the desired order
- Fixed an issue with audit log causing a failure  when a request is set with `Content-Type: application/json` but no body is sent
- Added support on the `select/beacon` to query a MS SQL DB. Also the tasks involving these databses will inject credentials prefixed with `MSSQL_`


## 0.0.6

We skipped few patch numbers due to local testing on updates.

- `image` field in values files now renamed to `backend` to avoid confusion
- Keycloak service now running on port 80
- Improved the cleanup cronjob
- Added support to dynamically set the frequency the cleanup job runs on (3 days default)
- `pullPolicy` setting is on the root level of values
- Added priorities on what runs when during updates
- Expanded autid logs to include request bodies, excluding sensitive information
- Covered GitHub organization rename
- Added License file

### Bugfixes

- Some pre-upgrade jobs were not correctly detected and replaced due to a lack of labels
- Added webOrigins in Keycloak to allow token validation from both within the cluster and from outside requests
- Fixed an issue with keycloak init credential job failing during updates
- Fixed an issue with keycloak wiping all configurations and auth backbone due to a incorrect body in the init script.
- Fixed an issue where admin users were incorrectly required to provide a project name in the headers
- Fixed an issue where audit logs were not considering failed requests


## 0.0.2

- Added Task execution service
- Added Keycloak, nginx templates
- Added pipenv vulnerability checks
- Added a cronjob to cleanup old results (> 3 days)
- Finalized helm chart
- Added API docs, rachable at `/docs`
- Token life can set dynamically through the chart values `token.life`, defaults to 30 days
- Added pipelines for building docker images and helm charts, and push them to repositories
- Keycloak with inifinispan caching on the DB to keep persistency with pod restarts
- Keycloak now recreates credentials with a chart upgrade
- Added support for azure deployments with storage account configuration
- Multiple Container Registries support
- Generalized the `initContaier` section for those objects that use the DB
- Non root checks on pods
- Expanded custom exception definitions
- Created custom k8s wrapper for most used processes
- Standardized column sizes (256 for smaller inputs, 4096 for larger ones)
- Added docker-compose setup for running tests on the CI and locally
- Optional DB pod deployment (mostly for local dev)


## 0.0.1

Initial implementation
- Helm chart basic structure
- Keycloak setup
- Backend with all needed endpoints
- nginx simple configuration
