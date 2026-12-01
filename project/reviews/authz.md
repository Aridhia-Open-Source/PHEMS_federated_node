# authz stack: review notes

PRs: #785, #760, #684, #687, #685, #688, #733, #689. Format and statuses: see [README](README.md).


## #785 authorization stack (open)

- No review comments.

## #760 docs(adr): 0037 Cedar Authz Grants (open)

- No review comments.

## #684 feat(nexus-api): grants DB and API (closed)

- **CodePint** `nexus/client/tests/contract/launch_response.json:10`: why are we only implementing owner_by now, why wasnt this after the initial db pr in this stack?. Status: deferred: drop `owned_by` after the stack merges (N-228, comment on #689)

## #687 feat(nexus-api): cedar setup (closed)

- **CodePint** `nexus/api/authz/policies.cedar:51`: **Claude:** ADR 0037 says normal users get at most `read`, `execute` and `operate` and that `write` and `manage` stay with admins, but nothing enforces it: a manage holder can grant `manage` to a `Users` account or group, and the grant rules above then let that user change the record and hand out.... Status: open

## #685 feat(nexus-api): cedar write enforcement (closed)

- **CodePint** `nexus/api/app/datasets_api.py:112`: **Claude:** With `?force=true` this soft-deletes every project's assignment of the dataset, but only `write` on the dataset is checked, never `write` on those projects. ADR 0037 says a cascading delete checks every record it would delete and deletes nothing if one is refused. Same in the trigger/.... Status: open
- **CodePint** `nexus/api/app/tasks_api.py:215`: **Claude:** Retry (and cancel) need `write` on the project, which ADR 0037 keeps with admins, so a user who runs tasks with `execute` can never retry or cancel their own. Retry is running a task again: check `execute` on the project, and re-check `execute` on the task's dataset like `post_tasks` .... Status: open

## #688 feat(authz): grants DB and API, cedar setup, write and read enforcement (open)

- No review comments.

## #733 feat(authz): roles.yaml permissions, named Cedar rules, logged decisions (merged into #785)

- **CodePint** `nexus/api/app/rules/authz.py:74`: why not use pydantic models (`Principal`). Draft answer: no strong reason; internal frozen values, never validated input. Switch for one style. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:107`: why not use pydantic models (`Decision`). Draft answer: as above. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:125`: hardcode the roles and policy files, or allow user config?. Draft answer: hardcoded on purpose for now (shipped in the image, checked at startup); site `.cedar` files are T-165 (#827). A small config object for the file names is a fair cleanup. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:131`: explain how the regex works. Draft answer: CamelCase to snake_case (`GitProvider` to `git_provider`); add a docstring example. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:32`: code smell (`ADMIN_ROLES`, `NodeRole`). Draft answer: agreed; `ADMIN_UNCHECKED` still guards some routes with the old role check beside Cedar. Give them Cedar rules and drop the import. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:33`: code smell (`GROUP`, `USER`). Draft answer: agreed; bare strings, make them an enum (grant subject type). Status: open
- **CodePint** `nexus/api/app/rules/authz.py:136`: `validate` more involved than expected, given cedarpy. Draft answer: cedarpy validation up to `validation_passed`; the rest probes that every action the code asks for is in the schema, so a typo fails at startup. Could be a schema lookup. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:158`: why are `validate` and `check` different. Draft answer: `validate` checks the Cedar files against the schema; `check_policies` checks our files (`@id` on every rule, `roles.yaml` matches the node roles and rule names). Could merge into one startup check. Status: open
- **CodePint** `nexus/api/app/rules/authz.py:129`: would fit an OOP pattern. Draft answer: agreed; a `PolicySet` class (load, validate, check, decide) instead of loose functions. Status: open
- **CodePint** `nexus/api/tests/authz/cases.yaml:3`: our own file or Cedar's?. Draft answer: ours; a test table (role, groups, grants, expected allow/deny) the policy tests run through Cedar. Status: open
- **CodePint** `nexus/api/authz/policies.cedar:1`: needs a fine tooth-comb review; functionally logical. Draft answer: agreed; include the #687 note (nothing caps normal users at read, execute, operate). Status: open

## #689 docs: auth docs and wiki (open)

- No review comments.
