# auth stack: review notes

PRs: #694, #714, #767, #682, #683, #686, #778. Format and statuses: see [README](README.md).


## #694 authentication stack (open)

- No review comments.

## #714 docs(adr): 0035 Keycloak Authentication (open)

- **finlob** `project/decisions/0035-api-authorization-oidc-authentication.md:17`: Is this (line 17) actually correct - it seems contradictory with the five provider calls per request.. Status: answered, open (last reply, CodePint: Checked and fixed.)

## #767 docs(adr): 0036 Roles and Accounts (open)

- No review comments.

## #682 chore(nexus-api): owner group removal (closed)

- No review comments.

## #683 feat(keycloak): keycloak roles and accounts (closed)

- **CodePint** `nexus/api/integration_tests/04_realm_state.py:7`: should these be here, shouldnt these be in an enum somewhere or loaded from a cedar file in future or something maybe. Status: answered, open (last reply, CodePint: **Claude:** Done in 8c12efb98: the test now reads the node roles and their `/roles` groups from `realms.json`, the one place Keycloak gets them, so it checks the live realm matches that file instead of a second copy. For nexus-api, #686 adds the role list on its side (and later the Cedar schema n...)
- **CodePint** `project/decisions/0037-keycloak-authentication-roles-and-system-accounts.md:109`: should be in adr pr, not here. Status: answered, open (last reply, CodePint: **Claude:** Reverted in 8c12efb98; ADR 0037 is unchanged on this branch. The note (superuser two-factor left out for now, could return as an optional setting) goes to the ADR PR, #714.)
- **CodePint** `k8s/federated-node/scripts/realms.json:116`: **Claude:** `Administrator` still holds realm-management `manage-users` and `manage-clients` (and `manage-authorization`), so any admin can call the Keycloak admin API with their own token, join `/roles/superuser`, and read the `global` client secret. That breaks ADR 0036's line that only SuperUs.... Status: open

## #686 feat(auth): owner group removal, keycloak roles and accounts, token verification (open)

- **CodePint** `build/kc-init/migrations/m004_token_verification.py:1`: not needed, needs to be removed at end of stack. Status: answered, open (last reply, CodePint: **Claude:** Removed in 6e660e79d. `realms.json` already has the 5 minute token lifespan and no Authorization Services, so a fresh realm needs nothing else. m003's comment no longer mentions m004.)
- **CodePint** `k8s/federated-node/templates/keycloak-configmap.yaml:40`: whats this for. Status: answered, open (last reply, CodePint: **Claude:** It made Keycloak advertise its in-cluster address in the discovery document for in-cluster callers. Nothing here reads that document (nexus-api uses `KEYCLOAK_JWKS_URL` directly), so it's back to `"false"` in 6e660e79d.)
- **CodePint** `k8s/federated-node/templates/_helpers.tpl:197`: public might not be the right word here. Status: answered, open (last reply, CodePint: **Claude:** Renamed to `keycloakHostnameUrl`, after `KC_HOSTNAME`, which it feeds. The comments now say "the node's host" instead of "public".)
- **CodePint** `nexus/api/app/helpers/wrappers.py:23`: this should be loaded from an application config and pydantic. Status: answered, open (last reply, CodePint: **Claude:** Now `AccessTokenConfig` (pydantic-settings) in `app/config.py`, for the issuer, JWKS URL and client. It follows `dagster/app/config.py`. The other `os.getenv` calls in nexus-api could move there too, as a follow-up.)
- **CodePint** `nexus/api/app/helpers/wrappers.py:28`: this should be an enum and live with the other enums. Status: answered, open (last reply, CodePint: **Claude:** `NodeRole(str, Enum)` in `app/models/node_role.py`, next to the other enums, with `ADMIN_ROLES`.)
- **CodePint** `nexus/api/app/helpers/wrappers.py:42`: this should be a DTO. Status: answered, open (last reply, CodePint: **Claude:** `Caller` is now a DTO in `app/dtos/caller.py`. Its `from_claims` does the one-node-role check.)
- **CodePint** `nexus/api/app/helpers/wrappers.py:56`: this could also live in the dto or a small classs. Status: answered, open (last reply, CodePint: **Claude:** Moved into a small class, `AccessTokenVerifier` in `app/helpers/access_token.py`. It holds the config and the cached JWKS client. `get_caller` is now two lines.)
- **CodePint** `nexus/api/app/tasks_api.py:69`: this goes with cedar right?. Status: answered, open (last reply, CodePint: **Claude:** Added a code comment at the check saying so (stopgap until Cedar read enforcement, auth/8 #688, T-076).)
- **CodePint** `nexus/api/app/users_api.py:22`: looks like a dto might be helpful here for validating input.. Status: answered, open (last reply, CodePint: **Claude:** Added `NewUserRequest` in `app/dtos/user.py`. Email is required, the role is limited to Users or Administrator, and a bad body is still a 400. `openapi.json` and the UI types are regenerated.)
- **CodePint** `nexus/api/app/clients/access_token.py:37`: **Claude:** Only tokens whose `azp` is the `global` client pass. ADR 0035/0036 have the operator and Dagster sign in as their own confidential clients with client credentials, so their tokens carry `azp` = their own client id and are all refused with a 401. Accept a configured list of client ids .... Status: open

## #778 docs(auth): auth docs and wiki (open)

- No review comments.
