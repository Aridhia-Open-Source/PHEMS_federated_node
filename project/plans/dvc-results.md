# Plan: results data through DVC ([ADR 0045](../decisions/0045-results-data-through-dvc.md))

One delivery path: DVC pushes the data to the project's `Storage`, git carries the pointers, `spec.json` and `run.json`, and the results pull request works as today. Replaces the `results.zip` in git ([0013](../decisions/0013-results-delivered-as-branch-and-pull-request.md)).

## 0. Local storage for development and tests

- Run Azurite (Azure Blob emulator) in the dev cluster: a `dev.k8s/` deployment like the dev databases, and a `mise run dev-storage` task to start it and create a container with blob versioning on. An S3 emulator (SeaweedFS) comes later, for the S3 route.
- A `Storage` record pointing at it; credentials as a Kubernetes Secret, as on a real site.
- First check there: `dvc push` to a worktree remote puts every file under the chosen path with its real name, and a re-push of the same task is a no-op. If Azurite's blob versioning falls short, test worktree remotes against a real Azure account once.
- Unit tests use a `local` remote; the dev cluster and e2e use Azurite.

## 1. The `Storage` resource

Copy the results repository pattern for each piece:
- **nexus-api models** (`app/models/`): `Storage` (global: `storages` table; name, type `azure`/`s3`/`gs`/`local`, location, path prefix, layout `objects`/`files`, secret name; `GrantableMixin`, `SoftDeleteMixin`, `CreatedByMixin`) and `ProjectStorage` (`project_storages`: the project's assignment and its folder). `Result` gains `storage_id`, `data_path`, `data_hash`. A new migration (`migrations/versions/004_…`).
- **API**: `app/routers/globals/storages_api.py` and the project assignment routes, DTOs (`app/dtos/`), grants and Cedar actions as for results repositories, validation (a location that matches the type; `local` needs no secret).
- **Operator**: a `Storage` CRD (`k8s/federated-node/crds/storage.yaml`) and its sync in `nexus_operator/sync.py`; the Project CRD names its storage.
- **Chart**: the default node-local storage, a PVC mounted into delivery run pods (`results.storage.local.size`), created as a `Storage` record when none is configured. `values.yaml`, `values.schema.json` and a helm-unittest suite.
- **fncli and the Dagster models**: parse the new DTOs.
- **UI**: a global Storage page and the project assignment, copied from results repositories; the result view shows where its data went.

## 2. Delivery (`dagster/app/delivery/`)

- `results.py` `ResultsDelivery._push`: replace `zip_dir` with `dvc init --subdir` (once per results repository layout), `dvc remote add` from the project's storage (worktree mode for the `files` layout), `dvc add <task dir>`, `dvc push`, then `git add` the `.dvc` files, `spec.json`, `run.json`, commit and push (`git_push.py` unchanged).
- Credentials from the storage's Secret into the DVC process environment only (`AZURE_STORAGE_*`, `AWS_*`), never into config files, arguments or logs.
- Record on the result (`PATCH`): `storage_id`, `data_path`, `data_hash`, next to `branch` and `commit_sha`.
- Size: `RESULTS_MAX_ZIP_BYTES` becomes a cap on what is committed to git; no cap on the data.
- API-requested tasks: layout `<target_dir>/api/<request id>/<task id>/`; delivery no longer requires a trigger pull request.
- Dependencies: `dvc[azure,s3,gs]` in `dagster/pyproject.toml`, then `mise run pip-compile --dir dagster`.

## 3. Tests

- Unit (`dagster/app/tests/`): delivery with a `local` remote in a temp dir: pointers committed, data in the remote, nothing large in git, credentials absent from the git config and logs; a re-run is a no-op.
- nexus-api: `Storage` and its assignment (routes, grants, validation), the result's data fields.
- Chart: the local storage PVC and its mount (helm-unittest); operator: `Storage` sync.
- E2E (on request): one task end to end with the node-local remote, one with Azurite (SeaweedFS for S3 later).

## 4. Docs

- ADR 0013: link 0045; drop the large-file open question.
- Wiki: a Storage page (types, layouts, credentials), the results page (where data goes), `Set-Up-A-Project` step for assigning storage, `Node-Config` (the `Storage` kind), `Researcher-Guide` (`dvc pull` to fetch delivered data).
- ADR indexes: `project/decisions/README.md`, `docs/README.md`.

## Effort

About a day with agents for steps 0-3 (the `Storage` resource is mostly copied from results repositories); docs alongside.
