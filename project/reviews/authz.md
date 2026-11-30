# authz stack: review notes

PRs: #785, #760, #684, #687, #685, #688, #733, #689. Format and statuses: see [README](README.md).


## #785 authorization stack (open)

- No review comments.

## #760 docs(adr): 0037 Cedar Authz Grants (open)

- No review comments.

## #684 feat(nexus-api): grants DB and API (closed)

- **CodePint** `nexus/client/tests/contract/launch_response.json:10`: why are we only implementing owner_by now, why wasnt this after the initial db pr in this stack?. Status: open

## #687 feat(nexus-api): cedar setup (closed)

- **CodePint** `nexus/api/authz/policies.cedar:51`: **Claude:** ADR 0037 says normal users get at most `read`, `execute` and `operate` and that `write` and `manage` stay with admins, but nothing enforces it: a manage holder can grant `manage` to a `Users` account or group, and the grant rules above then let that user change the record and hand out.... Status: open

## #685 feat(nexus-api): cedar write enforcement (closed)

- **CodePint** `nexus/api/app/datasets_api.py:112`: **Claude:** With `?force=true` this soft-deletes every project's assignment of the dataset, but only `write` on the dataset is checked, never `write` on those projects. ADR 0037 says a cascading delete checks every record it would delete and deletes nothing if one is refused. Same in the trigger/.... Status: open
- **CodePint** `nexus/api/app/tasks_api.py:215`: **Claude:** Retry (and cancel) need `write` on the project, which ADR 0037 keeps with admins, so a user who runs tasks with `execute` can never retry or cancel their own. Retry is running a task again: check `execute` on the project, and re-check `execute` on the task's dataset like `post_tasks` .... Status: open

## #688 feat(authz): grants DB and API, cedar setup, write and read enforcement (open)

- No review comments.

## #733 feat(authz): roles.yaml permissions, named Cedar rules, logged decisions (open)

- No review comments.

## #689 docs: auth docs and wiki (open)

- No review comments.
