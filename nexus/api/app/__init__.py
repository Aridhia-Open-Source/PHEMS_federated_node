"""
Entrypoint for nexus-api: uvicorn --factory app:create_app.
Every router is registered here up front; a router module owns its routes and nothing else.
Deny by default: every router needs a signed-in caller with a node role, except the ones in OPEN_ROUTERS.
Every route declares an Access check (ADR 0037), and every unchecked one a role gate of its own: nexus-api does
not start if one has none.
The Cedar policies are validated here too: nexus-api does not start if they fail. On startup a new policy
hash is recorded in policy_versions.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi_pagination import add_pagination

from app.routers import auth_api, grants_api, healthcheck_api
from app.routers.globals import (
    datasets_api, git_providers_api, results_repositories_api, secrets_api, setting_groups_api, settings_api,
    trigger_repositories_api, users_api,
)
from app.routers.projects import project_trigger_repositories_api, projects_api, results_api, tasks_api
from app.errors import register_error_handlers
from app.rules.authz import check_policies, record_policy_version, routes_without_access, unchecked_without_gate
from app.helpers.wrappers import require_role
from app.models.node_role import NodeRole
from app.middleware import SessionMiddleware, TrailingSlashMiddleware

logging.basicConfig(level=logging.WARN)
logger = logging.getLogger('main')
logger.setLevel(logging.INFO)

# The only routers reachable without a token. Keep this list short.
OPEN_ROUTERS = (
    healthcheck_api.probes_router,  # /, /ready_check, /health_check: the probes
    auth_api.router,  # /login, /refresh_token, PUT /global/users/reset-password: getting a token
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup: records the policy files' hash in policy_versions if it is new."""
    record_policy_version()
    yield


def list_routers() -> tuple:
    """Every router, in the order they are included."""
    return (
        healthcheck_api.probes_router, auth_api.router, projects_api.router, datasets_api.router, tasks_api.router,
        results_api.router, users_api.router, trigger_repositories_api.router,
        project_trigger_repositories_api.router, secrets_api.router, git_providers_api.router,
        results_repositories_api.router, setting_groups_api.router, settings_api.router, healthcheck_api.router,
        tasks_api.all_router,
        *grants_api.routers,
    )


def create_app() -> FastAPI:
    check_policies()
    app = FastAPI(title="Federated Node", redirect_slashes=False, lifespan=lifespan)
    register_error_handlers(app)
    # The last added runs first: the session scope wraps everything
    app.add_middleware(SessionMiddleware)
    app.add_middleware(TrailingSlashMiddleware)

    unchecked = routes_without_access(list_routers())
    if unchecked:
        raise RuntimeError(f"Routes without an Access check: {', '.join(unchecked)}")
    ungated = unchecked_without_gate([router for router in list_routers() if router not in OPEN_ROUTERS])
    if ungated:
        raise RuntimeError(f"Unchecked routes without a role gate: {', '.join(ungated)}")
    for router in list_routers():
        signed_in = router not in OPEN_ROUTERS
        app.include_router(router, dependencies=[Depends(require_role(*NodeRole))] if signed_in else None)
    # After the routers: it adds the page and size parameters to every route whose response_model is a Page
    add_pagination(app)
    return app
