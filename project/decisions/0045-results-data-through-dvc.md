# 0045. Results data through DVC, one delivery path for every site

## Context

Results are delivered as a pushed branch plus a results pull request ([0013](0013-results-delivered-as-branch-and-pull-request.md), [0015](0015-run-keys-retries-and-results-pr-sync.md)). The run's artifacts travel inside git as `results.zip`, capped at `RESULTS_MAX_ZIP_BYTES` (10 MiB by default). This leaves three gaps:

- **Size:** results above the cap have no route, and large files bloat every clone of the results repository for good.
- **Where the data lands:** many sites already move data through object storage (Azure Blob, S3, GCS). Their downstream tools read files from a storage location, not from a git repository, and some can only receive data there.
- **API-requested tasks:** delivery finds the trigger pull request to build its layout, so a task requested through the task API is not delivered ([0013](0013-results-delivered-as-branch-and-pull-request.md), open questions).

The Federated Node is a framework deployed at many sites. Each site-specific delivery route (direct upload to a bucket, a second mechanism for large files, a separate route for API tasks) would have to be built, secured and supported at every site, and would rebuild the record that the git route already gives. Differences between sites are to be configuration of one path, not separate paths.

## Decision

Every result is delivered through one path. Git carries the record; [DVC](https://dvc.org) carries the data.

1. **Track:** the delivery job adds the run's artifacts to a DVC-tracked directory in the results checkout (`dvc add`), under the same layout as today (`<target_dir>/<repo>/<pr>/<task id>/`; for API-requested tasks `<target_dir>/api/<request id>/<task id>/`). Git receives only the small `.dvc` pointer files, next to `spec.json` and `run.json`.
2. **Push the data:** `dvc push` uploads the data to the project's storage (below). It runs before the git push, so a pointer in git never refers to data that is not in storage.
3. **Push the record:** commit and push the branch as today; the results pull request is opened and tracked by the existing sensor ([0015](0015-run-keys-retries-and-results-pr-sync.md)).
4. **Record:** the result records where its data went (its storage, the path and the content hash) next to `branch` and `commit_sha`.

Where the data goes is a resource of its own, `Storage`, managed like every other node resource:

- **Global `Storage`:** a name, a type (Azure Blob, S3, GCS, or a node-local volume), its location (account and container, or bucket), a path prefix, a layout, and credentials in a Kubernetes Secret referenced by name ([0007](0007-secrets-and-secret-providers.md)). It is grantable and soft-deletable like the other global resources, and is set through the API, the UI or the operator's `Storage` resource ([0032](0032-declarative-node-config-through-an-operator.md)).
- **Project assignment:** a project is assigned a storage for its results, with the project's folder under it, the same way it is assigned its results repository. The Project resource names it.
- **Default:** a node-local storage (a volume on the node) when a site configures none, so the path is the same everywhere; only where the data lands differs.
- **Layout:** `objects` stores data content-addressed, as DVC does by default. `files` writes ordinary files under the project's folder with their real names (a DVC worktree remote, which needs object versioning on the container or bucket), for sites whose downstream tools read the storage directly.
- **No DVC in the model:** `Storage` describes a storage location. DVC is how delivery writes to it, and is configured from the storage at delivery time.
- **Size cap:** `RESULTS_MAX_ZIP_BYTES` no longer applies to the data; a smaller cap applies to what goes into git (pointers and metadata). The data's size is bounded by the site's storage.

Delivery stays a Dagster job in a run pod ([0021](0021-nexus-api-owns-the-record-and-the-rules.md)): nexus-api decides that a result may be delivered and records the outcome; Dagster carries out `dvc add`, `dvc push`, `git commit` and `git push`.

### Outbound-only and airlocked environments

The node only ever opens outbound connections. Both transfers in this path, `dvc push` to storage and `git push` to the results repository, are outbound HTTPS calls started by the node, so the design adds no inbound route and no new kind of network access:

- **Storage as the hand-over point:** an environment whose only permitted exchange is an object-storage location (an airlock export area or a bucket that both sides can reach) receives the result data there. Neither side has to accept a connection from the other.
- **Plain files for the receiving side:** with the `files` layout the data arrives as ordinary files under a known path, so existing import, review and export processes keep working without git or DVC on the receiving side.
- **The record stays separate from the data:** git holds pointers, `spec.json` and `run.json`, never the data. The repository can live on the node's own Gitea, with no external git host needed, while the data alone crosses to the storage location.
- **Credentials:** a storage's credentials are a Kubernetes Secret referenced by name, never in values, git or logs.

## Consequences

- One delivery path for every site and for both trigger sources (pull request and task API).
- `Storage` is a new global resource with a project assignment, following the existing resource pattern (model, API, DTOs, grants, operator kind, UI).
- No size limit set by git; the results repository stays small and fast to clone.
- Sites can receive results in their own storage, in their own layout, without running git.
- The results pull request, its review and its history work as before; reviewers see the pointer files, `spec.json` and `run.json`, and fetch the data with `dvc pull` (or read it from storage) when they need it.
- The Dagster image gains `dvc` with the storage extras it supports (`dvc[azure,s3,gs]`).
- A run pod needs scratch space for the DVC cache of one task's results.
- Storage retention and garbage collection are the site's concern; the node never deletes delivered data.

## Alternatives considered

- **Keep the zip in git ([0013](0013-results-delivered-as-branch-and-pull-request.md)):** simple, but capped, and every result stays in every clone.
- **Git LFS:** needs LFS support and quota on every git host, and the receiving side still reads from git, not from storage.
- **DVC remote settings on the results repository:** ties storage to one repository and puts a tool's name in the model; a `Storage` resource can be shared, granted and assigned like the rest.
- **Upload straight to object storage without git:** a second delivery path, with no record of what was delivered, from which request, or where it went.
- **A delivery target per site (bucket, git, both):** several mechanisms to build and support; the earlier design that had them is what this replaces.

## Open questions

- The `files` layout on Azure Blob with versioning: confirm on Azurite and once on a real account.
- Whether small results should skip DVC; the default is no, to keep one path.
- A notification route for the receiving side when new data lands (polling storage or the API is the default).
