# Demo deck review (changes since 2026-12-09)

Deck: `docs/demo/deck.pptx`, now 31 slides (was 29). Numbers below are the new order.

## Video section (left exactly as it was)

Slides 20, 21, 23, 24 embed the four videos (deploy, add a project, run a task, UI tour). Slide 22 ("Task and results flow") introduces the run-a-task video and is also untouched. Their XML and notes are byte-identical to the previous deck.

## Slides

| # | Title | Gist |
|---|---|---|
| 1 | Running the PHEMS Federated Node | Title and agenda |
| 2 | Architecture | Diagram: site repo, Flux, operator, nexus-api, tasks |
| 3 | Services (1/5) | Traefik, nexus-api |
| 4 | Services (2/5) | nexus-ui, Postgres (changed) |
| 5 | Services (3/5) | Keycloak, Dagster (notes changed) |
| 6 | Services (4/5) | Task pods, Flux |
| 7 | Services (5/5) | SOPS, nexus operator |
| 8 | Auth 1: sign in | Keycloak tokens, system accounts |
| 9 | Auth 2: roles | Node roles (changed) |
| 10 | Auth 3: grants and policies | Grants, Cedar |
| 11 | Three ways to run the node | Helm, Helm + operator, Flux + operator (notes changed) |
| 12 | GitOps 1: Flux, the software | Loop 1 diagram |
| 13 | GitOps 2: operator, the config | Loop 2 diagram |
| 14 | Namespaces and layout | Namespace split |
| 15 | Dagster sensors | The sensors (notes changed) |
| 16 | Node settings switch the sensors | NEW |
| 17 | Task lifecycle and pinning | States, snapshot |
| 18 | How a task reaches its data | Run Secret and ConfigMap |
| 19 | Running a task through the API | NEW |
| 20 | Video: Deploy a node with Flux | VIDEO |
| 21 | Video: Add a project | VIDEO |
| 22 | Task and results flow | Diagram introducing the run-a-task video |
| 23 | Video: Run a task | VIDEO |
| 24 | Video: Tour of the node's UI | VIDEO |
| 25 | Change management | Upgrade, roll back, rotation, limits |
| 26 | Operations | Health and API, logs, audit, backups (merged) |
| 27 | Security 1: network isolation | Egress rules |
| 28 | Security 2: data and secrets | Secrets, results, revoke |
| 29 | Next: results through DVC and Storage | NEW |
| 30 | What changed from 1.x (1/2) | Backend, access, work, results (changed) |
| 31 | What changed from 1.x (2/2) | Flux, SOPS, network, tooling |

## Changes and why

- Slide 4 (Postgres): "connections use TLS" is now "every connection requires TLS" (#842: every database connection requires TLS; `DATABASE_SSL` removed). Notes list which connections.
- Slide 9 (roles): NodeAdmin and Administrator bullets match the role table in Authentication.md (NodeAdmin = Administrator plus manage on every record and node settings). Notes say six roles and record the renames (Dagster is System, Service is Operator). The slide has no room for the Users and System rows, so they stay in the notes.
- Slide 5, 15 (notes): Dagster code is in `engine/codelocs/core`, shared helpers in `engine/lib`; settings_sync switches sensors.
- Slide 11 (notes): the e2e happy path now also runs on Flux with a local Gitea site repository.
- Slide 30 (1.x changes, work bullet): tasks start from a merged pull request or the task API with the same spec (#839), not only from pull requests.
- Merged: old slide 23 (Datasets, results, API, health) into Operations (26). Its health bullet duplicated Operations, its dataset and results bullets are on slides 18 and 22, and its API/fncli bullet is now the first Operations bullet. Dataset types and wiki pages moved into the Operations notes.
- Added 16, "Node settings switch the sensors": real gap. Sensors are now switched by `sensor.<name>` node settings and the always-on `settings_sync` sensor; nexus-api no longer calls Dagster.
- Added 19, "Running a task through the API": left-to-right diagram. Grant on the project and dataset, POST with the PR spec shape, Cedar check and pinned config (PENDING), launcher sensor, pod against the dataset, status in nexus-api. States that results for API tasks are delivered under <target_dir>/api/<task id>/ (PR #872)
- Added 29, "Next: results through DVC and Storage": marked planned, not built (ADR 0045). The ADR is on `origin/adr/dvc-results`, not on this branch.

## Considered, not changed

- Security 1 (27) repeats egress bullets from slides 6, 14 and 18. Kept: it is the security summary.
- Slides 2, 12, 13 are images (architecture, GitOps loops); not regenerated.
- The wiki page Sign-In-And-Roles.md still has the heading "The five roles"; slide 9 notes cite it.
- Not rendered: no LibreOffice in this environment, so layout was checked by measuring text with Liberation Sans (Arial metrics) against the box sizes. Slides 4, 9, 15, 16, 19, 26, 29, 30 fit.
