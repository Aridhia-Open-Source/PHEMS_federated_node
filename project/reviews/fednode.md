# fednode stack: review notes

PRs: #764, #765, #696, #806, #808, #809, #810, #811, #812, #814, #766, #742, #762, #777. Format and statuses: see [README](README.md).


## #764 fednode stack (open)

- No review comments.

## #765 docs(adr): 0039 Fednode Shared Package (merged)

- No review comments.

## #696 refactor: shared clients (merged)

- **CodePint** `nexus/fednode/http.py:167`: **Claude:** This PR now mounts the retry by default, and urllib3's Retry honours Retry-After up to 6 h (`retry_after_max` defaults to 21600). A 429 with a long Retry-After from nexus-api or its proxy then stalls a Dagster sensor tick or an operator handler (which share one adapter) far past the 1.... Status: open

## #806 refactor: API on the shared fednode clients (merged)

- No review comments.

## #808 refactor(api): dissolve tasks/ into models and fednode TaskCompute (merged)

- **CodePint** `nexus/api/app/clients/run_resources.py:47`: what about default datasets?. Status: open
- **CodePint** `nexus/api/app/models/project_results_repository.py:62`: what is this for?. Status: open

## #809 refactor(api): dissolve repos/ into models and helpers/git (merged)

- **CodePint** `nexus/api/app/models/project_trigger_repository.py:127`: kinda hate this, need to revisit. Status: open
- **liamsmith-Aridhia** `nexus/api/app/helpers/git.py:69`: three blank lins here, not sure why linter didn't pick it up. Status: answered, open (last reply, CodePint: Will fix after rebasing the stack.)

## #810 refactor(api): fednode client errors, 422 for validation, drop wrappers (merged)

- **liamsmith-Aridhia** `nexus/api/app/clients/secret_store.py:76`: NIT: `KubernetesClient(in_cluster=IN_CLUSTER)` is repeated a ton, maybe a small helper or something would be better?. Status: answered, open (last reply, CodePint: Good shout, will add a helper after the stack rebase.)

## #811 refactor(api): request models for dict-body routes (open)

- **CodePint** `nexus/api/app/dtos/dataset.py:125`: What is this crap for?. Status: open

## #812 refactor(api): request models for the remaining routes (open)

- **CodePint** `nexus/api/app/dtos/task_spec.py:125`: Im not sure why we still have executors, I expect a future PR will remove them. Status: open
- **CodePint** `nexus/api/app/projects/projects_api.py:111`: kind of feel like this should just be handled by the framework or middleware or dto. Status: open

## #814 refactor(api): Keycloak, Dagster, git and Kubernetes code through fednode clients (open)

- No review comments.

## #766 refactor: fncli into fednode (open)

- No review comments.

## #742 refactor: unified settings (open)

- **CodePint** `nexus/api/app/config.py:19`: why not call this settings and match the base class and instance singleton naming,. Status: open
- **CodePint** `nexus/api/app/helpers/keycloak.py:31`: is this fallback logic still needed. Status: open
- **CodePint** `nexus/api/app/helpers/task_resources.py:65`: the task_resources and kubernetes and node setting seem a bit incoherent could they be renamed or nested?. Status: open
- **CodePint** `nexus/api/app/config.py:78`: could and should this live in KubernetesConfig. Status: open
- **CodePint** `nexus/api/app/config.py:14`: I feel like maybe helpers and config are a bit disjointed now and we are carrying over an old design which might not work. Status: open
- **CodePint** `nexus/api/app/clients/dagster.py:62`: should this be under a dagster settings pydantic class. Status: open
- **CodePint** `nexus/api/app/clients/keycloak.py:19`: do we want this to silently fallback, could lead to issues. explicit would be better if its not a total pain. Status: open
- **CodePint** `nexus/api/app/database/uri.py:18`: this needs to be `ssl if settings.database.ssl is not None else ssl`. Status: open
- **CodePint** `nexus/api/app/dtos/task_spec.py:10`: these should just be from app.helpers import const then you can do const.RESOURE_REGEX etc without changing imports. Status: open
- **CodePint** `nexus/api/app/tasks/task_resources.py:14`: this should be `from app.settings import settings` surely give the use of settings naming everywhere?. Status: open
- **CodePint** `nexus/api/app/tasks/task_resources.py:59`: we will revisit the clients and classes in helpers etc later on. Status: open
- **CodePint** `nexus/api/app/tasks/task_resources.py:11`: dont you think this could just be called task.resources (filename). Status: open
- **CodePint** `nexus/api/app/secrets_api.py:52`: maybe just do namespaces = settings.kubernetes.namespaces. Status: open

## #762 refactor(chart): postgres service config (open)

- No review comments.

## #777 docs(fednode): fednode docs and wiki (open)

- No review comments.

## Follow-ups (our own notes)

- **CodePint** `nexus/api/app/models/project_trigger_repository.py` `create_triggers` (#809): hard to read. Use the relationship for "no trigger yet" (`~PullRequest.triggers.any(project_trigger_repository_id=self.id)`), `sa.tuple_(merged_at, number) > (cursor_at, cursor_number)` for the cursor, and move the query into `_pending_pull_requests()`. Status: open
- **liamsmith-Aridhia** (#810): `KubernetesClient(in_cluster=IN_CLUSTER)` repeated everywhere; add one API-side factory and use it at every call site. Status: deferred, small PR on top of the fednode stack (#809/#810 are merged).
- **liamsmith-Aridhia** `nexus/api/app/helpers/git.py:69` (#809): three blank lines. Status: deferred, same follow-up PR.
