#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# Flux in the dev cluster, delivering the node from an independent Gitea site repository (ADR 0031).
# Start Docker Gitea with `mise run gitea-bootstrap`; the application itself is installed only after
# the prepared `demo-install` branch is merged into main.
#
# Usage:
#   ./scripts/flux.sh publish 0.0.1-dev  # package this chart as that version, push it to the kind registry
#   ./scripts/flux.sh up       # install Flux, create fn-site, and push the application as demo-install
#   ./scripts/flux.sh site-install # existing site repository: take the cluster, remove the old Flux and release, then up
#   ./scripts/flux.sh site-secrets # existing site repository (SITE_REPO_URL, SITE_REPO_PATH): open a PR with its encrypted Secrets
#   ./scripts/flux.sh connect  # FLUX_REPO=<github url>: install Flux and point it at that site repository
#   ./scripts/flux.sh sops-key # make this cluster's age key (once) and load it into Flux, so it decrypts SOPS files
#   ./scripts/flux.sh status   # Flux objects, and the release's helm history
#   ./scripts/flux.sh down     # remove Flux and the fn-site repository; Docker Gitea is managed separately
#   ./scripts/flux.sh purge    # down, then remove the releases (node and projects), their data and PVCs (teardown.sh)
#   ./scripts/flux.sh check    # fail if Flux manages the release (deploy.sh and teardown.sh call it)
#
# The loop (bump, revert, config edit) is in docs/versions/2.x/docs/Flux-Dev-Loop.md.
###############################################################################

COMMAND="${1:-}"

source scripts/load_env.sh
# Optional: SITE_REPO_URL, SITE_REPO_PATH and SITE_REPO_TOKEN for an existing site repository (gitignored via *.env)
# shellcheck disable=SC1091
[ ! -f .flux.env ] || source .flux.env
source scripts/gitea_lib.sh

KIND_DIR=site-example/kind
SITE_REPO=fn-site
LOCAL_SITE_DIR=.local/fn-site
LOCAL_SITE_URL="${GITEA_LOCAL_URL:-http://localhost:4000}"
HR_NAME=fn
# Flux's own objects (the site repository and its Kustomization) live with Flux
FLUX_NS=flux-system
# SOPS: the age key Flux decrypts the site repository's encrypted files with. Its private half stays out of
# git (bootstrap/ is gitignored) and in the cluster as this Secret.
SOPS_SECRET=sops-age
# Docker-backed Gitea joins the kind network as gitea-bootstrap. Override this for a real site.
SITE_URL_IN_CLUSTER="${GITEA_SITE_URL:-http://gitea-bootstrap:3000}/$GITEA_ADMIN_USER/$SITE_REPO.git"
# An existing site repository on any git host (GitHub, GitLab, ...): set SITE_REPO_URL and SITE_REPO_TOKEN (a
# read token) and Flux reads it directly. No Gitea is used and nothing is created or deleted in the repository.
SITE_REPO_URL="${SITE_REPO_URL:-}"
SITE_REPO_USER="${SITE_REPO_USER:-flux}"
# The folder Flux applies. A repository holding several clusters (clusters/sandbox, clusters/qa) points at one of them.
SITE_REPO_PATH="${SITE_REPO_PATH:-./}"

# Is a HelmRelease managing the dev release? Quiet when Flux is not installed.
flux_manages_release() {
  [ -n "$(kubectl get helmreleases.helm.toolkit.fluxcd.io -n "$NAMESPACE" -o name 2>/dev/null)" ]
}

# One age key file per cluster, named by the kubectl context, so a site never loads (or shares) another cluster's
# private key. The dev cluster's is bootstrap/sops/kind-fn.agekey.
age_key_file() {
  local context
  context="$(kubectl config current-context)"
  echo "bootstrap/sops/${context//[^A-Za-z0-9._-]/_}.agekey"
}

ensure_age_key() {
  AGE_KEY_FILE="$(age_key_file)"
  if [ ! -f "$AGE_KEY_FILE" ]; then
    mkdir -p "$(dirname "$AGE_KEY_FILE")"
    age-keygen -o "$AGE_KEY_FILE"
  fi
}

# Make this cluster's age key if there is none, and load its private half as the Secret Flux decrypts with
load_sops_key() {
  ensure_age_key
  kubectl create secret generic "$SOPS_SECRET" -n "$FLUX_NS" \
    --from-file=age.agekey="$AGE_KEY_FILE" \
    --dry-run=client -o yaml | kubectl apply -f -
  echo "Age key $AGE_KEY_FILE loaded as $FLUX_NS/$SOPS_SECRET, public key $(age_public_key)"
}

age_public_key() {
  age-keygen -y "$(age_key_file)"
}

prepare_kind_storage() {
  while IFS= read -r node; do
    docker exec "$node" sh -c 'mkdir -p /data/db /data/dagster/artifacts /data/gitea /data/projects/datasets && chmod 777 /data/gitea'
  done < <(kind get nodes --name fn)
}

case "$COMMAND" in
  ###############################################################################
  # PUBLISH
  ###############################################################################
  publish)
    # The dev stand-in for the chart a v* tag publishes to ghcr.io (.github/workflows/build.yml)
    VERSION="${2:?usage: $0 publish VERSION}"
    DIST="$(mktemp -d)"
    trap 'rm -rf "$DIST"' EXIT
    (cd k8s/federated-node && { helm dependency build || helm dependency update; })
    helm package k8s/federated-node --version "$VERSION" --app-version "$VERSION" -d "$DIST"
    helm push "$DIST/federated-node-$VERSION.tgz" oci://localhost:5001/charts --plain-http
    ;;

  ###############################################################################
  # UP
  ###############################################################################
  up)
    # site-example/kind names the release and namespace; they must be the ones deploy.sh used
    if ! grep -q "releaseName: $RELEASE_NAME\$" "$KIND_DIR/helmrelease.yaml" \
      || ! grep -q "namespace: $NAMESPACE\$" "$KIND_DIR/helmrelease.yaml"; then
      echo "$KIND_DIR/helmrelease.yaml is for release fn-dev in namespace fn, .dev.env has $RELEASE_NAME in $NAMESPACE" >&2
      exit 1
    fi

    ./scripts/deploy_owner.sh claim

    prepare_kind_storage
    kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
    # projects: the operator's Role there (site-example/kind/values.yaml operator.watchNamespaces) needs the namespace to exist
    for namespace in keycloak fn-operator tasks projects; do
      kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
    done

    echo
    echo "=== Installing Flux ======================================================"
    flux check --pre
    flux install
    load_sops_key

    if [ -z "$SITE_REPO_URL" ]; then
      echo
      echo "=== Site repository $GITEA_ADMIN_USER/$SITE_REPO =========================="
      gitea_connect
      if [ "$(gitea_ensure_repo "$SITE_REPO")" = created ]; then
        # Seed only the validation workflow on main. The application is installed by the first PR.
        TEMPLATE_DIR=.local/site-template
        ./scripts/site_template.sh "$TEMPLATE_DIR"
        rm -rf "$LOCAL_SITE_DIR"
        mkdir -p "$LOCAL_SITE_DIR/.gitea" "$LOCAL_SITE_DIR/ci"
        cp -r "$TEMPLATE_DIR/.gitea/." "$LOCAL_SITE_DIR/.gitea/"
        cp -r "$TEMPLATE_DIR/ci/." "$LOCAL_SITE_DIR/ci/"
        cp "$TEMPLATE_DIR/README.md" "$LOCAL_SITE_DIR/README.md"
        cat > "$LOCAL_SITE_DIR/kustomization.yaml" <<'YAML'
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources: []
YAML
        git -C "$LOCAL_SITE_DIR" init -q -b main
        git -C "$LOCAL_SITE_DIR" remote add origin "$LOCAL_SITE_URL/$GITEA_ADMIN_USER/$SITE_REPO.git"
        git -C "$LOCAL_SITE_DIR" add .
        git -C "$LOCAL_SITE_DIR" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q -m "Site: enable pull request validation"
        gitea_git -C "$LOCAL_SITE_DIR" push -q origin main

        # Prepare the complete application as a candidate branch; merging this PR is the first install.
        git -C "$LOCAL_SITE_DIR" checkout -q -b demo-install
        cp -r "$TEMPLATE_DIR"/. "$LOCAL_SITE_DIR"/
        sed -i "s/AGE_PUBLIC_KEY/$(age_public_key)/" "$LOCAL_SITE_DIR"/.sops.yaml
        EMAIL="$KEYCLOAK_FIRST_USER_EMAIL" PASSWORD="$KEYCLOAK_FIRST_USER_PASSWORD" \
          yq -i '.stringData.EMAIL = strenv(EMAIL) | .stringData.PASSWORD = strenv(PASSWORD)' "$LOCAL_SITE_DIR"/secrets/sops/first-user-secret.yaml
        sops --config "$LOCAL_SITE_DIR/.sops.yaml" encrypt -i "$LOCAL_SITE_DIR/secrets/sops/first-user-secret.yaml"
        USERNAME="${KEYCLOAK_SUPERUSER_USERNAME:-}" PASSWORD="${KEYCLOAK_SUPERUSER_PASSWORD:-}" \
          yq -i '.stringData.USERNAME = strenv(USERNAME) | .stringData.PASSWORD = strenv(PASSWORD)' "$LOCAL_SITE_DIR"/secrets/sops/superuser-secret.yaml
        sops --config "$LOCAL_SITE_DIR/.sops.yaml" encrypt -i "$LOCAL_SITE_DIR/secrets/sops/superuser-secret.yaml"
        git -C "$LOCAL_SITE_DIR" add .
        git -C "$LOCAL_SITE_DIR" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q -m "Site: install Federated Node through Flux"
        gitea_git -C "$LOCAL_SITE_DIR" push -q -u origin demo-install
        git -C "$LOCAL_SITE_DIR" checkout -q main
        echo "Seeded main and pushed application candidate branch demo-install"
        echo "Local site checkout: $LOCAL_SITE_DIR"
      else
        if [ ! -d "$LOCAL_SITE_DIR/.git" ]; then
          mkdir -p "$(dirname "$LOCAL_SITE_DIR")"
          gitea_git clone -q "$(gitea_repo_url "$SITE_REPO")" "$LOCAL_SITE_DIR"
          git -C "$LOCAL_SITE_DIR" remote set-url origin "$LOCAL_SITE_URL/$GITEA_ADMIN_USER/$SITE_REPO.git"
        fi
        echo "Using local site checkout: $LOCAL_SITE_DIR"
      fi
    fi

    echo
    echo "=== Pointing Flux at the site repository ================================"
    if [ -n "$SITE_REPO_URL" ]; then
      FLUX_SITE_URL=$SITE_REPO_URL
      FLUX_SITE_USER=$SITE_REPO_USER
      FLUX_SITE_PASSWORD=${SITE_REPO_TOKEN:?set SITE_REPO_TOKEN to a read token for SITE_REPO_URL}
      FLUX_SITE_INTERVAL=1m
    else
      FLUX_SITE_URL=$SITE_URL_IN_CLUSTER
      FLUX_SITE_USER=$GITEA_ADMIN_USER
      FLUX_SITE_PASSWORD=$GITEA_ADMIN_PASSWORD
      FLUX_SITE_INTERVAL=5s
    fi
    flux create secret git "$SITE_REPO-auth" -n "$FLUX_NS" \
      --url="$FLUX_SITE_URL" \
      --username="$FLUX_SITE_USER" \
      --password="$FLUX_SITE_PASSWORD"
    flux create source git "$SITE_REPO" -n "$FLUX_NS" \
      --url="$FLUX_SITE_URL" \
      --branch=main \
      --secret-ref="$SITE_REPO-auth" \
      --interval="$FLUX_SITE_INTERVAL"
    flux create kustomization "$SITE_REPO" -n "$FLUX_NS" \
      --source="GitRepository/$SITE_REPO" \
      --path="$SITE_REPO_PATH" \
      --prune=true \
      --decryption-provider=sops \
      --decryption-secret="$SOPS_SECRET" \
      --interval=5s

    echo
    echo
    echo "=== Waiting for Flux source (up to 5m) ================================"
    kubectl wait "gitrepository/$SITE_REPO" -n "$FLUX_NS" --for=condition=Ready --timeout=5m
    kubectl wait "kustomization/$SITE_REPO" -n "$FLUX_NS" --for=condition=Ready --timeout=5m

    echo
    echo "=== Flux Ready ==========================================================="
    if [ -n "$SITE_REPO_URL" ]; then
      echo "Flux is watching main of $SITE_REPO_URL. Merge a pull request there to change $RELEASE_NAME."
    else
      echo "Flux is watching main. Merge the demo-install PR to install $RELEASE_NAME."
      echo "Site repository: $GITEA_URL/$GITEA_ADMIN_USER/$SITE_REPO"
    fi
    echo "The loop: docs/versions/2.x/docs/Flux-Dev-Loop.md"
    ;;

  ###############################################################################
  # SOPS-KEY
  ###############################################################################
  sops-key)
    # FLUX_SITE: a site checkout (mise run flux sops-key --site DIR); its .sops.yaml gets this cluster's public key
    kubectl get namespace "$FLUX_NS" >/dev/null 2>&1 || kubectl create namespace "$FLUX_NS" >/dev/null
    load_sops_key
    if [ -n "${FLUX_SITE:-}" ]; then
      sed -i -E "s/^(\s*age: ).*/\1$(age_public_key)/" "$FLUX_SITE/.sops.yaml"
      echo "Public key written to $FLUX_SITE/.sops.yaml"
    fi
    ;;

  ###############################################################################
  # CONNECT
  ###############################################################################
  connect)
    # Install Flux and point it at a site repository on GitHub, signing in as the `gh` login (its token is never printed)
    : "${FLUX_REPO:?usage: mise run flux connect --repo https://github.com/<org>/<site> [--path ./]}"
    SITE_REPO_URL="$FLUX_REPO" SITE_REPO_PATH="${FLUX_PATH:-./}" SITE_REPO_TOKEN="$(gh auth token)" "$0" up
    ;;

  ###############################################################################
  # SITE-SECRETS
  ###############################################################################
  site-secrets)
    : "${SITE_REPO_URL:?set SITE_REPO_URL to the site repository}"
    folder="${SITE_REPO_PATH%/}"
    ensure_age_key
    SITE_DIR=.local/site-template
    ./scripts/site_template.sh "$SITE_DIR"
    slug="${SITE_REPO_URL#https://github.com/}"
    slug="${slug%.git}"
    branch="local-secrets-$(date +%Y%m%d%H%M%S)"
    checkout=".local/site-secrets"
    target="$checkout/${folder#.}"
    target="${target%/}"

    rm -rf "$checkout"
    mkdir -p "$(dirname "$checkout")"
    gh repo clone "$slug" "$checkout" -- -q
    git -C "$checkout" checkout -q -b "$branch"

    mkdir -p "$target/secrets/sops"
    cp "$SITE_DIR/.sops.yaml" "$target/.sops.yaml"
    cp "$SITE_DIR"/secrets/sops/{kustomization,first-user-secret,superuser-secret}.yaml "$target/secrets/sops/"
    sed -i "s/AGE_PUBLIC_KEY/$(age_public_key)/" "$target/.sops.yaml"
    EMAIL="$KEYCLOAK_FIRST_USER_EMAIL" PASSWORD="$KEYCLOAK_FIRST_USER_PASSWORD" \
      yq -i '.stringData.EMAIL = strenv(EMAIL) | .stringData.PASSWORD = strenv(PASSWORD)' "$target"/secrets/sops/first-user-secret.yaml
    # sops leaves empty values in plain text, and the site PR check refuses them: both must be set
    USERNAME="${KEYCLOAK_SUPERUSER_USERNAME:?set KEYCLOAK_SUPERUSER_USERNAME in .dev.env}" \
      PASSWORD="${KEYCLOAK_SUPERUSER_PASSWORD:?set KEYCLOAK_SUPERUSER_PASSWORD in .dev.env}" \
      yq -i '.stringData.USERNAME = strenv(USERNAME) | .stringData.PASSWORD = strenv(PASSWORD)' "$target/secrets/sops/superuser-secret.yaml"
    sops --config "$target/.sops.yaml" encrypt -i "$target/secrets/sops/first-user-secret.yaml"
    sops --config "$target/.sops.yaml" encrypt -i "$target/secrets/sops/superuser-secret.yaml"
    grep -q "secrets/sops" "$target/kustomization.yaml" ||
      sed -i '0,/^resources:/s|^resources:|resources:\n  - secrets/sops|' "$target/kustomization.yaml"

    git -C "$checkout" add .
    git -C "$checkout" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q \
      -m "feat(secrets): encrypted first-user and superuser Secrets for ${folder:-the site}"
    git -C "$checkout" push -q -u origin "$branch"
    (cd "$checkout" && gh pr create --fill --head "$branch")
    echo "Merge that PR, then: ./scripts/flux.sh up"
    ;;

  ###############################################################################
  # SITE-INSTALL
  ###############################################################################
  site-install)
    : "${SITE_REPO_URL:?set SITE_REPO_URL to the site repository}"
    : "${SITE_REPO_TOKEN:?set SITE_REPO_TOKEN to a read token for SITE_REPO_URL}"
    FORCE_OWNER=1 ./scripts/deploy_owner.sh claim
    if kubectl get namespace "$FLUX_NS" >/dev/null 2>&1; then
      # `down` keeps what the old site applied, so the new site would inherit its node config. Delete that
      # config while the operator still runs to take it out of nexus-api (suspended first, so Flux won't put it back).
      flux suspend kustomization "$SITE_REPO" -n "$FLUX_NS"
      kubectl delete "$(kubectl api-resources --api-group=fn.aridhia.com -o name | paste -sd,)" -A \
        -l "kustomize.toolkit.fluxcd.io/name=$SITE_REPO" --timeout=5m
      "$0" down
    fi
    ./scripts/teardown.sh
    "$0" up
    ;;

  ###############################################################################
  # STATUS
  ###############################################################################
  status)
    flux get sources git -n "$FLUX_NS"
    flux get kustomizations -n "$FLUX_NS"
    flux get helmreleases -n "$NAMESPACE" 2>/dev/null || echo "No HelmRelease objects in $NAMESPACE yet"
    ;;

  ###############################################################################
  # DOWN
  ###############################################################################
  down)
    ./scripts/deploy_owner.sh check

    echo "=== Removing Flux ========================================================"
    # flux uninstall drops the finalizers before it deletes the Flux objects, so the Helm release
    # and everything it made stay. Suspending first stops a reconcile starting meanwhile.
    flux suspend helmrelease "$HR_NAME" -n "$NAMESPACE" 2>/dev/null || true
    flux suspend kustomization "$SITE_REPO" -n "$FLUX_NS" 2>/dev/null || true
    flux uninstall --silent
    kubectl delete configmap -n "$NAMESPACE" -l "kustomize.toolkit.fluxcd.io/name=$SITE_REPO" --ignore-not-found

    if [ -z "$SITE_REPO_URL" ]; then
      echo
      echo "=== Deleting the site repository ========================================="
      gitea_connect
      gitea_api DELETE "/repos/$GITEA_ADMIN_USER/$SITE_REPO" >/dev/null 2>&1 || true
      echo "Deleted $GITEA_ADMIN_USER/$SITE_REPO (if it was there)"
      echo "Kept local site checkout at $LOCAL_SITE_DIR"
    fi

    echo
    echo "Release $RELEASE_NAME kept at its current version; mise run deploy takes it back to the dev images."
    ;;

  ###############################################################################
  # PURGE
  ###############################################################################
  purge)
    "$0" down
    echo
    echo "=== Removing the node config (custom resources) =========================="
    # While the operator still runs, so it removes what each one made; the next site would pick them up
    fn_kinds="$(kubectl api-resources --categories fn -o name | paste -sd, -)"
    [[ -z "$fn_kinds" ]] || kubectl delete "$fn_kinds" --all -A --ignore-not-found --timeout=120s
    echo
    echo "=== Removing the Flux-installed releases ================================="
    # down leaves them in place; the HelmRelease name differs from RELEASE_NAME, which teardown.sh removes
    helm uninstall "$HR_NAME" -n "$NAMESPACE" --ignore-not-found || true
    helm uninstall projects -n projects --ignore-not-found || true
    ./scripts/teardown.sh
    ;;

  ###############################################################################
  # CHECK
  ###############################################################################
  check)
    if flux_manages_release; then
      echo "Flux manages the release in $NAMESPACE: run mise run flux down first, or it puts the release back." >&2
      exit 1
    fi
    ;;

  *)
    echo "usage: $0 publish VERSION|up|site-install|site-secrets|sops-key|status|down|purge|check" >&2
    exit 2
    ;;
esac
