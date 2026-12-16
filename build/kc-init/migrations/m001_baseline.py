"""
The realm baseline: what a realm imported from realms.json still needs (see migrations/__init__.py).

- The user profile: firstName and lastName not required, and the realm's userProfileEnabled flag.
- The client secret rotation policy, so regenerating the `global` client secret keeps the PREVIOUS
  secret valid for a grace period. Without it the rotation CronJob is an immediate cutover: every pod
  still holding the old value fails until it picks up the new one. The grace period is far longer than
  the ~2 minutes Kubernetes needs to sync a mounted Secret into running pods.

The node roles, their /roles groups, the global client's groups mapper and the Administrator role
without realm-management's manage-* roles all come from realms.json itself.
"""
import logging

from fednode.clients.keycloak.admin import KeycloakAdmin

from common import is_response_good

logger = logging.getLogger('realm_migrations')

VERSION = 1
DESCRIPTION = "baseline: user profile and the client secret rotation policy"

# Client-policy names the platform owns. Kept distinct so a GET-modify-PUT can replace just these
# entries and leave any operator-defined profiles and policies alone.
SECRET_ROTATION_PROFILE = "fn-client-secret-rotation"
SECRET_ROTATION_POLICY = "fn-client-secret-rotation-policy"


def set_users_required_fields(admin: KeycloakAdmin):
    """The users' firstName and lastName are not required."""
    response = admin.user_profile()
    is_response_good(response)

    profile = response.json()
    for attribute in profile["attributes"]:
        if attribute["name"] in ["firstName", "lastName"]:
            attribute.pop("required", None)

    is_response_good(admin.update_user_profile(profile))


def enable_user_profile_at_realm_level(admin: KeycloakAdmin):
    response = admin.realm()
    is_response_good(response)

    realm = response.json()
    realm["attributes"]["userProfileEnabled"] = True
    is_response_good(admin.update_realm(realm))


def set_client_secret_rotation_policy(
        admin: KeycloakAdmin,
        expiration_period: int = 7776000,
        rotated_expiration_period: int = 43200,
        remaining_rotation_period: int = 604800):
    """
    Configure Keycloak's client secret rotation, for the `global` client.

    Requires the `client-secret-rotation` feature, which is off by default in Keycloak -- otherwise
    the `secret-rotation` executor is not registered and Keycloak rejects the profile. It is enabled
    in build/keycloak/kc-features.txt.

    Property names are Keycloak's own; note `remaining-rotation-period`, not
    `remain-expiration-period`, which 500s with a NullPointerException.

    Both endpoints replace the whole list, so this reads the current state and substitutes only the
    platform's own entries.
    """
    logger.info("Configuring the client secret rotation policy")

    profiles_resp = admin.client_profiles()
    is_response_good(profiles_resp)
    # globalProfiles are Keycloak's own built-ins and are read-only; PUT accepts only `profiles`.
    profiles = [
        profile for profile in (profiles_resp.json().get("profiles") or [])
        if profile.get("name") != SECRET_ROTATION_PROFILE
    ]
    profiles.append({
        "name": SECRET_ROTATION_PROFILE,
        "description": "Managed by the Federated Node. Gives rotated client secrets a grace period.",
        "executors": [
            {
                "executor": "secret-rotation",
                "configuration": {
                    "expiration-period": str(expiration_period),
                    "rotated-expiration-period": str(rotated_expiration_period),
                    "remaining-rotation-period": str(remaining_rotation_period)
                }
            }
        ]
    })
    is_response_good(admin.update_client_profiles({"profiles": profiles}))

    policies_resp = admin.client_policies()
    is_response_good(policies_resp)
    policies = [
        policy for policy in (policies_resp.json().get("policies") or [])
        if policy.get("name") != SECRET_ROTATION_POLICY
    ]
    policies.append({
        "name": SECRET_ROTATION_POLICY,
        "description": "Managed by the Federated Node. Applies secret rotation to the global client.",
        "enabled": True,
        # Scoped to confidential clients, which is what `global` is. Keycloak's own documented
        # example for secret rotation uses this condition.
        #
        # Deliberately NOT client-updater-context: its only valid values are ByAuthenticatedUser,
        # ByAnonymous, ByInitialAccessToken and ByRegistrationAccessToken -- there is no "admin API"
        # option, so it does not express what is wanted here.
        "conditions": [
            {
                "condition": "client-access-type",
                "configuration": {"type": ["confidential"]}
            }
        ],
        "profiles": [SECRET_ROTATION_PROFILE]
    })
    is_response_good(admin.update_client_policies({"policies": policies}))
    logger.info("Client secret rotation policy applied")


def migrate(admin: KeycloakAdmin):
    set_users_required_fields(admin)
    enable_user_profile_at_realm_level(admin)
    set_client_secret_rotation_policy(admin)
