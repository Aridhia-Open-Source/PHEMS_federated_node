"""
The realm baseline: run-once realm settings that realms.json does not carry, auto-discovered from this package.

Why this exists
---------------
`realms.json` is applied only by `kc.sh start --import-realm`, which skips a realm that already
exists, and `RealmSetup.partial_import()` only adds what is missing. Realm settings outside the
collections partialImport takes (the client secret rotation policy, the user profile) go here.

One baseline
------------
Like the nexus-api database (ADR 0023), the realm has a single baseline migration, `m001_baseline`.
There are no installs to carry forward: a realm change is made in realms.json or in the baseline, and
the realm is recreated. The discovery below stays so a later migration can be added when there are
installs to move.

A migration module exports three names:

    VERSION      = 1                           # int, contiguous from 1
    DESCRIPTION  = "what it does"              # shown in the realm-init log
    def migrate(admin: KeycloakAdmin): ...     # the work, on the node's realm

Each migration must be idempotent: the version is advanced only after it succeeds, so a failure
part-way through runs it again.
"""
import importlib
import logging
import pkgutil

from fednode.clients.keycloak.admin import KeycloakAdmin

from common import is_response_good

logger = logging.getLogger('realm_migrations')

REALM_VERSION_ATTRIBUTE = "fn_realm_version"


def _discover():
    """
    Import every migration module in this package and return them ordered by VERSION.

    Validated, so two branches that each add the same VERSION fail loudly rather than one of them
    silently never running.
    """
    by_version = {}
    for found in pkgutil.iter_modules(__path__):
        if found.name.startswith('_'):
            continue
        module = importlib.import_module(f"{__name__}.{found.name}")
        for attr in ("VERSION", "DESCRIPTION", "migrate"):
            if not hasattr(module, attr):
                raise RuntimeError(
                    f"migration module '{found.name}' does not define {attr} -- see migrations/__init__.py"
                )
        if module.VERSION in by_version:
            raise RuntimeError(
                f"duplicate migration VERSION {module.VERSION}: "
                f"'{by_version[module.VERSION].__name__}' and '{module.__name__}'"
            )
        by_version[module.VERSION] = module

    versions = sorted(by_version)
    if versions != list(range(1, len(versions) + 1)):
        raise RuntimeError(
            f"migration VERSIONs must be contiguous and start at 1, got {versions}"
        )
    return [by_version[v] for v in versions]


MIGRATIONS = _discover()


def get_realm(admin: KeycloakAdmin) -> dict:
    response = admin.realm()
    is_response_good(response)
    return response.json()


def get_realm_version(admin: KeycloakAdmin) -> int:
    """
    Which migrations have already been applied.

    Stored as a realm attribute rather than a Kubernetes ConfigMap or annotation because
    realm-init's Role is read-only (get/watch/list on pods and statefulsets), so a Kubernetes-side
    marker would require granting it write access.
    """
    attributes = get_realm(admin).get("attributes") or {}
    raw = attributes.get(REALM_VERSION_ATTRIBUTE)
    if raw in (None, ""):
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        logger.warning(f"Unparseable {REALM_VERSION_ATTRIBUTE}={raw!r}, treating as 0")
        return 0


def set_realm_version(version: int, admin: KeycloakAdmin):
    # GET-modify-PUT: a partial PUT drops fields the platform does not know about, which would
    # silently revert operator configuration.
    realm = get_realm(admin)
    attributes = realm.get("attributes") or {}
    attributes[REALM_VERSION_ATTRIBUTE] = str(version)
    realm["attributes"] = attributes
    is_response_good(admin.update_realm(realm))
    logger.info(f"Realm migration version is now {version}")


def run_migrations(admin: KeycloakAdmin):
    """Apply every migration newer than the version recorded on the realm (`fn_realm_version`)."""
    current = get_realm_version(admin)
    target = MIGRATIONS[-1].VERSION if MIGRATIONS else 0

    # Logged unconditionally so `kubectl logs` answers "did migrations apply?" without guesswork.
    # A permanently failing migration otherwise just looks like a CrashLoopBackOff.
    logger.info(f"Realm migrations: at version {current}, target {target}")

    if current >= target:
        logger.info("Realm is up to date, no migrations to apply")
        return

    for module in MIGRATIONS:
        if module.VERSION <= current:
            continue
        logger.info(f"Applying realm migration {module.VERSION}: {module.DESCRIPTION}")
        module.migrate(admin)
        # Advance per migration, not once at the end. Any failure exits the process and the kubelet
        # restarts it, so a batch-level bump would re-run everything that had already succeeded.
        set_realm_version(module.VERSION, admin)

    logger.info("Realm migrations complete")
