# Plan: results data through DVC ([ADR 0045](../decisions/0045-results-data-through-dvc.md))

One delivery path: DVC pushes the data to the results repository's remote, git carries the pointers, `spec.json` and `run.json`, and the results pull request works as today. Replaces the `results.zip` in git ([0013](../decisions/0013-results-delivered-as-branch-and-pull-request.md)).

## 0. Spike (half a day)

- `dvc push` to a worktree remote on Azure Blob with versioning (Azurite locally, then a real account): files under the chosen path with their real names, re-push of the same task is a no-op, permissions needed.
- Same against MinIO (S3) for the dev cluster.
- Outcome: the remote settings to support, written into the ADR's open question.

## 1. Configuration of the remote

- **nexus-api** (`app/models/results_repository.py`): DVC remote settings on `ResultsRepository`: `dvc_remote_url`, `dvc_remote_type` (`azure`, `s3`, `gs`, `local`), `dvc_worktree` (bool), `dvc_secret` (NodeSecret name). A new migration (`migrations/versions/004_…`), the DTOs, the router and the state/validation rules (a URL that matches the type; `local` needs no secret).
- **Operator**: the `Repository` CRD (`k8s/federated-node/crds/repository.yaml`) gains a `dvc` block for results repositories; `nexus_operator/sync.py` maps it.
- **Chart**: the default node-local remote, a PVC mounted into delivery run pods (`results.dvc.local.size`), used when a results repository has no remote. `values.yaml`, `values.schema.json` and a helm-unittest suite.
- **UI**: the remote fields on the results repository form; the result view shows where its data went.

## 2. Delivery (`dagster/app/delivery/`)

- `results.py` `ResultsDelivery._push`: replace `zip_dir` with `dvc init --subdir` (once per results repository layout), `dvc remote add` from the repository's settings, `dvc add <task dir>`, `dvc push`, then `git add` the `.dvc` files, `spec.json`, `run.json`, commit and push (`git_push.py` unchanged).
- Credentials from the NodeSecret into the DVC process environment only (`AZURE_STORAGE_*`, `AWS_*`), never into config files, arguments or logs.
- Record on the result (`PATCH`): `data_remote`, `data_path`, `data_md5`, next to `branch` and `commit_sha`; `Result` model and DTO fields in nexus-api.
- Size: `RESULTS_MAX_ZIP_BYTES` becomes a cap on what is committed to git; no cap on the data.
- API-requested tasks: layout `<target_dir>/api/<request id>/<task id>/`; delivery no longer requires a trigger pull request.
- Dependencies: `dvc[azure,s3,gs]` in `dagster/pyproject.toml`, then `mise run pip-compile --dir dagster`.

## 3. Tests

- Unit (`dagster/app/tests/`): delivery with a `local` remote in a temp dir: pointers committed, data in the remote, nothing large in git, credentials absent from the git config and logs; a re-run is a no-op.
- nexus-api: remote settings validation, DTOs, the result's data fields.
- Chart: the local remote PVC and its mount (helm-unittest).
- E2E (on request): one task end to end with the node-local remote; one with MinIO.

## 4. Docs

- ADR 0013: link 0045; drop the large-file open question.
- Wiki: the results page (where data goes, the remote settings, worktree remotes for sites that read storage directly), `Set-Up-A-Project` step for the results repository, `Researcher-Guide` (`dvc pull` to fetch delivered data).
- ADR indexes: `project/decisions/README.md`, `docs/README.md`.

## Effort

About a day with agents for steps 1-3 after the spike; docs alongside.
