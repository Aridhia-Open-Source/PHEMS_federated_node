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
2. **Push the data:** `dvc push` uploads the data to the results repository's DVC remote. It runs before the git push, so a pointer in git never refers to data that is not in storage.
3. **Push the record:** commit and push the branch as today; the results pull request is opened and tracked by the existing sensor ([0015](0015-run-keys-retries-and-results-pr-sync.md)).
4. **Record:** the result records where its data went (remote, path, content hash) next to `branch` and `commit_sha`.

The DVC remote is configuration of the results repository, not a separate delivery target:

- **Remote:** a URL and type (Azure Blob, S3, GCS, or a node-local path), with credentials in a Kubernetes Secret referenced by name ([0007](0007-secrets-and-secret-providers.md)), set through the API, the UI or the operator's `Repository` resource ([0032](0032-declarative-node-config-through-an-operator.md)).
- **Default:** a node-local remote (a volume on the node) when a site configures none, so the path is the same everywhere; only where the data lands differs.
- **Layout:** by default DVC stores data content-addressed (`files/md5/…`). Where a site's downstream tools need ordinary files, the remote is a DVC worktree remote (`worktree: true`, storage with object versioning), which writes the files under the chosen path with their real names.
- **Size cap:** `RESULTS_MAX_ZIP_BYTES` no longer applies to the data; a smaller cap applies to what goes into git (pointers and metadata). The data's size is bounded by the site's storage.

Delivery stays a Dagster job in a run pod ([0021](0021-nexus-api-owns-the-record-and-the-rules.md)): nexus-api decides that a result may be delivered and records the outcome; Dagster carries out `dvc add`, `dvc push`, `git commit` and `git push`.

### Outbound-only and airlocked environments

The node only ever opens outbound connections. Both transfers in this path, `dvc push` to storage and `git push` to the results repository, are outbound HTTPS calls started by the node, so the design adds no inbound route and no new kind of network access:

- **Storage as the hand-over point:** an environment whose only permitted exchange is an object-storage location (an airlock export area or a bucket that both sides can reach) receives the result data there. Neither side has to accept a connection from the other.
- **Plain files for the receiving side:** with a worktree remote the data arrives as ordinary files under a known path, so existing import, review and export processes keep working without git or DVC on the receiving side.
- **The record stays separate from the data:** git holds pointers, `spec.json` and `run.json`, never the data. The repository can live on the node's own Gitea, with no external git host needed, while the data alone crosses to the storage location.
- **Credentials:** storage credentials are Kubernetes Secrets referenced by name, never in values, git or logs.

## Consequences

- One delivery path for every site and for both trigger sources (pull request and task API).
- No size limit set by git; the results repository stays small and fast to clone.
- Sites can receive results in their own storage, in their own layout, without running git.
- The results pull request, its review and its history work as before; reviewers see the pointer files, `spec.json` and `run.json`, and fetch the data with `dvc pull` (or read it from storage) when they need it.
- The Dagster image gains `dvc` with the storage extras it supports (`dvc[azure,s3,gs]`).
- A run pod needs scratch space for the DVC cache of one task's results.
- Storage retention and garbage collection are the site's concern; the node never deletes delivered data.

## Alternatives considered

- **Keep the zip in git ([0013](0013-results-delivered-as-branch-and-pull-request.md)):** simple, but capped, and every result stays in every clone.
- **Git LFS:** needs LFS support and quota on every git host, and the receiving side still reads from git, not from storage.
- **Upload straight to object storage without git:** a second delivery path, with no record of what was delivered, from which request, or where it went.
- **A delivery target per site (bucket, git, both):** several mechanisms to build and support; the earlier design that had them is what this replaces.

## Open questions

- Worktree remotes on Azure Blob with versioning: confirm behaviour and permissions in a short spike before relying on them.
- Whether small results should skip DVC; the default is no, to keep one path.
- A notification route for the receiving side when new data lands (polling storage or the API is the default).
