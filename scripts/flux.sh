#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# Flux in the dev cluster, delivering the node from a site repository (ADR 0031).
# Start Docker Gitea with `mise run gitea up`, push the images and chart with `mise run build`.
#
# Usage (from `mise run flux ...`):
#   site create <URL> <template> --admin-email <email> [--overlay <dir>] [--superuser <username>]
#                                # a new site repository in Docker Gitea from <template> (a git URL or a folder), with
#                                # <dir> laid over it: the chart version, the site's age key and its encrypted first-user
#                                # Secret, installed on main; makes it the current site
#   site use <URL>               # make <URL> the current site (FN_SITE in .generated.env)
#   site secret set <name> key=value ... [-n <namespace>]
#                                # an encrypted Secret in the current site repository, committed to main
#   up [URL] [--login]           # Flux in the cluster, reading main of URL (else the current site); waits for the node;
#                                # --login then signs fncli in as the site's first user (password decrypted from the site repository)
#   status                       # Flux objects, and the release's helm history
#   down                         # Flux prunes what the site applied (the node, its Secrets and config), then Flux is removed; the site repository stays
#   purge                        # down, then remove the releases (node and projects), their data and PVCs (teardown.sh)
#   check                        # fail if Flux manages the release (deploy.sh and teardown.sh call it)
#
# A site on another host (GitHub, GitLab, ...) is made by hand from the template; `up` reads it with SITE_REPO_TOKEN
# (a read token; SITE_REPO_USER, SITE_REPO_PATH in .flux.env) and needs its age key in bootstrap/sops/<site name>.agekey.
# The loop (bump, revert, config edit) is in docs/versions/2.x/docs/Flux-Dev-Loop.md.
###############################################################################

COMMAND="${1:-}"

source scripts/load_env.sh
# Optional: SITE_REPO_USER, SITE_REPO_TOKEN and SITE_REPO_PATH for a site repository on another host (gitignored via *.env)
# shellcheck disable=SC1091
[ ! -f .flux.env ] || source .flux.env
source scripts/gitea_lib.sh

# Flux's object name for the site (one site per cluster, so a new site replaces the last one's objects)
SITE_REPO=fn-site
LOCAL_SITES_DIR=.local/site
LOCAL_SITE_URL="${GITEA_LOCAL_URL:-http://localhost:4000}"
HR_NAME=fn
# Flux's own objects (the site repository and its Kustomization) live with Flux
FLUX_NS=flux-system
# SOPS: the age key Flux decrypts the site repository's encrypted files with. Its private half stays out of
# git (bootstrap/ is gitignored) and in the cluster as this Secret.
SOPS_SECRET=sops-age
# Docker-backed Gitea joins the kind network as gitea-bootstrap
GITEA_IN_CLUSTER_URL="${GITEA_SITE_URL:-http://gitea-bootstrap:3000}"
# The folder Flux applies. A repository holding several clusters (clusters/sandbox, clusters/qa) points at one of them.
SITE_REPO_PATH="${SITE_REPO_PATH:-./}"
SITE_REPO_USER="${SITE_REPO_USER:-flux}"

die() {
  echo "$*" >&2
  exit 1
}

# Is a HelmRelease managing the dev release? Quiet when Flux is not installed.
flux_manages_release() {
  [ -n "$(kubectl get helmreleases.helm.toolkit.fluxcd.io -n "$NAMESPACE" -o name 2>/dev/null)" ]
}

# set_generated_env KEY VALUE: set one key of .generated.env, keeping every other line
set_generated_env() {
  touch .generated.env
  { grep -v "^$1=" .generated.env || true; echo "$1=$2"; } > .generated.env.tmp
  mv .generated.env.tmp .generated.env
}

# site_name URL: the repository's name, which names the site's age key
site_name() {
  local name="${1%/}"
  name="${name##*/}"
  echo "${name%.git}"
}

# A site on the Docker Gitea: its URL is under LOCAL_SITE_URL, as <owner>/<name>
is_docker_gitea() {
  [[ "${1%/}" == "$LOCAL_SITE_URL/"* ]]
}

# site_owner URL: the <owner> of a Docker Gitea site URL
site_owner() {
  local path="${1%/}"
  path="${path#"$LOCAL_SITE_URL"/}"
  path="${path%.git}"
  echo "${path%%/*}"
}

# One age key per site, so a site never loads (or shares) another's private key
age_key_file() {
  echo "bootstrap/sops/$(site_name "$1").agekey"
}

# Make the site's age key if there is none
ensure_age_key() {
  local key_file
  key_file="$(age_key_file "$1")"
  if [ ! -f "$key_file" ]; then
    mkdir -p "$(dirname "$key_file")"
    age-keygen -o "$key_file" 2>/dev/null
  fi
}

# Load the site's age key (a private half) as the Secret Flux decrypts with
load_sops_key() {
  local key_file
  key_file="$(age_key_file "$1")"
  [ -f "$key_file" ] || die "No age key $key_file for $1: it is made by mise run flux site create"
  kubectl create secret generic "$SOPS_SECRET" -n "$FLUX_NS" \
    --from-file=age.agekey="$key_file" \
    --dry-run=client -o yaml | kubectl apply -f -
  echo "Age key $key_file loaded as $FLUX_NS/$SOPS_SECRET, public key $(age-keygen -y "$key_file")"
}

prepare_kind_storage() {
  while IFS= read -r node; do
    docker exec "$node" sh -c 'mkdir -p /data/db /data/dagster/artifacts /data/gitea /data/projects/datasets && chmod 777 /data/gitea'
  done < <(kind get nodes --name fn)
}

# set_secret_values FILE key=value ...: set stringData keys of every Secret in FILE (none may be empty)
set_secret_values() {
  local file="$1" pair
  shift
  for pair in "$@"; do
    [[ "$pair" == *=* ]] || die "Expected key=value, got: $pair"
    [ -n "${pair#*=}" ] || die "The value of ${pair%%=*} is empty"
    KEY="${pair%%=*}" VALUE="${pair#*=}" yq -i '.stringData[strenv(KEY)] = strenv(VALUE)' "$file"
  done
}

# site_git URL ARGS...: git against a site repository with its credentials
site_git() {
  local url="$1"
  shift
  if is_docker_gitea "$url"; then
    gitea_connect
    gitea_git "$@"
  else
    git -c "http.extraHeader=Authorization: Basic $(printf '%s:%s' "$SITE_REPO_USER" "${SITE_REPO_TOKEN:?set SITE_REPO_TOKEN to a token for $url}" | base64 -w0)" "$@"
  fi
}

# site_create URL TEMPLATE --admin-email EMAIL [--superuser NAME]
site_create() {
  local url="${1:-}" template="${2:-}" email="" superuser="" overlay=""
  [ -n "$url" ] && [ -n "$template" ] || die "usage: flux site create <URL> <template> --admin-email <email> [--overlay <dir>] [--superuser <username>]"
  shift 2
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --admin-email) email="${2:?--admin-email needs a value}"; shift 2 ;;
      --overlay) overlay="${2:?--overlay needs a value}"; shift 2 ;;
      --superuser) superuser="${2:?--superuser needs a value}"; shift 2 ;;
      *) die "Unknown option: $1" ;;
    esac
  done
  [ -n "$email" ] || die "--admin-email is required"
  [ -z "$overlay" ] || [ -d "$overlay" ] || die "Overlay $overlay is not a folder"
  url="${url%/}"
  is_docker_gitea "$url" || die "flux site create only makes repositories in the Docker Gitea ($LOCAL_SITE_URL/<owner>/<name>); for $url make the repo yourself from the template"
  : "${FN_CHART_VERSION:?run mise run build first}"
  local name owner dir key_file public_key
  name="$(site_name "$url")"
  owner="$(site_owner "$url")"
  [ "$owner" = "$GITEA_ADMIN_USER" ] || die "The Docker Gitea site belongs to $GITEA_ADMIN_USER, not $owner"
  dir="$LOCAL_SITES_DIR/$name"

  gitea_connect
  if gitea_api GET "/repos/$owner/$name" >/dev/null 2>&1; then
    die "$url already exists"
  fi

  mkdir -p "$LOCAL_SITES_DIR"
  ./scripts/site_template.sh "$template" "$dir" "$overlay"
  ensure_age_key "$url"
  key_file="$(age_key_file "$url")"
  public_key="$(age-keygen -y "$key_file")"
  sed -i "s/AGE_PUBLIC_KEY/$public_key/g" "$dir/.sops.yaml"
  VERSION="$FN_CHART_VERSION" yq -i '.spec.chart.spec.version = strenv(VERSION)' "$dir/helmrelease.yaml"

  local password superuser_password=""
  password="$(openssl rand -hex 16)"
  EMAIL="$email" yq -i '.stringData.EMAIL = strenv(EMAIL)' "$dir/secrets/sops/first-user-secret.yaml"
  PASSWORD="$password" yq -i '(select(.metadata.namespace == "keycloak") | .stringData.PASSWORD) = strenv(PASSWORD)' "$dir/secrets/sops/first-user-secret.yaml"
  sops --config "$dir/.sops.yaml" encrypt -i "$dir/secrets/sops/first-user-secret.yaml"
  if [ -n "$superuser" ]; then
    superuser_password="$(openssl rand -hex 16)"
    set_secret_values "$dir/secrets/sops/superuser-secret.yaml" "USERNAME=$superuser" "PASSWORD=$superuser_password"
    sops --config "$dir/.sops.yaml" encrypt -i "$dir/secrets/sops/superuser-secret.yaml"
  else
    rm "$dir/secrets/sops/superuser-secret.yaml"
    yq -i 'del(.resources[] | select(. == "superuser-secret.yaml"))' "$dir/secrets/sops/kustomization.yaml"
    yq -i 'del(.superuserSecret)' "$dir/values.yaml"
  fi

  git -C "$dir" init -q -b main
  git -C "$dir" remote add origin "$url.git"
  git -C "$dir" add .
  git -C "$dir" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q -m "Site: $name from $template"
  gitea_ensure_repo "$name" >/dev/null
  gitea_git -C "$dir" push -q origin main
  set_generated_env FN_SITE "$url"

  echo "Site $url created (checkout $dir, age key $key_file); it is now the current site (FN_SITE)."
  echo "First user: $email  password: $password   (shown once)"
  [ -z "$superuser" ] || echo "Superuser: $superuser  password: $superuser_password   (shown once)"
}

# site_secret_set NAME key=value ... [-n NAMESPACE]: an encrypted Secret in the current site repository
site_secret_set() {
  local name="${1:-}" namespace=fn-operator pairs=() url="${FN_SITE:-}"
  [ -n "$name" ] || die "usage: flux site secret set <name> key=value ... [-n <namespace>]"
  shift
  while [ "$#" -gt 0 ]; do
    case "$1" in
      -n|--namespace) namespace="${2:?$1 needs a value}"; shift 2 ;;
      *) pairs+=("$1"); shift ;;
    esac
  done
  [ "${#pairs[@]}" -gt 0 ] || die "give at least one key=value"
  [ -n "$url" ] || die "No current site: mise run flux site use <URL>"
  local site dir file
  site="$(site_name "$url")"
  dir="$LOCAL_SITES_DIR/$site-work"
  [ -f "$(age_key_file "$url")" ] || die "No age key $(age_key_file "$url") for $url"
  rm -rf "$dir"
  mkdir -p "$LOCAL_SITES_DIR"
  site_git "$url" clone -q "$url.git" "$dir"
  file="secrets/sops/$name-secret.yaml"
  mkdir -p "$dir/secrets/sops"
  NAME="$name" NAMESPACE_="$namespace" yq -n '.apiVersion = "v1" | .kind = "Secret" | .metadata.name = strenv(NAME) | .metadata.namespace = strenv(NAMESPACE_) | .type = "Opaque"' > "$dir/$file"
  set_secret_values "$dir/$file" "${pairs[@]}"
  sops --config "$dir/.sops.yaml" encrypt -i "$dir/$file"
  FILE="$(basename "$file")" yq -i '.resources = ((.resources // []) + [strenv(FILE)] | unique)' "$dir/secrets/sops/kustomization.yaml"
  git -C "$dir" add .
  git -C "$dir" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q -m "feat(secrets): encrypted Secret $name in $namespace"
  site_git "$url" -C "$dir" push -q origin main
  echo "Secret $namespace/$name committed to main of $url"
}

case "$COMMAND" in
  ###############################################################################
  # SITE
  ###############################################################################
  site)
    case "${2:-}" in
      create)
        shift 2
        site_create "$@"
        ;;
      use)
        [ -n "${3:-}" ] || die "usage: flux site use <URL>"
        set_generated_env FN_SITE "${3%/}"
        echo "Current site: ${3%/} (FN_SITE in .generated.env)"
        ;;
      secret)
        [ "${3:-}" = set ] || die "usage: flux site secret set <name> key=value ... [-n <namespace>]"
        shift 3
        site_secret_set "$@"
        ;;
      *)
        die "usage: $0 site create|use|secret ..."
        ;;
    esac
    ;;

  ###############################################################################
  # UP
  ###############################################################################
  up)
    LOGIN=0
    ARGS=()
    for arg in "${@:2}"; do
      if [ "$arg" = --login ]; then LOGIN=1; else ARGS+=("$arg"); fi
    done
    if [ -n "${ARGS[0]:-}" ]; then
      SITE_URL="${ARGS[0]%/}"
      echo "Site: $SITE_URL (the argument)"
    elif [ -n "${FN_SITE:-}" ]; then
      SITE_URL="$FN_SITE"
      echo "Site: $SITE_URL (FN_SITE, the current site)"
    else
      die "No site: give a URL (flux up <URL>) or make one current (flux site create, flux site use <URL>)"
    fi
    [ -f "$(age_key_file "$SITE_URL")" ] || die "No age key $(age_key_file "$SITE_URL") for $SITE_URL: mise run flux site create makes it, or put the site's private key there"

    ./scripts/deploy_owner.sh claim

    prepare_kind_storage
    kubectl create namespace "$NAMESPACE" --dry-run=client -o yaml | kubectl apply -f -
    # projects: the operator's Role there (site-example operator.watchNamespaces) needs the namespace to exist
    for namespace in keycloak fn-operator tasks projects; do
      kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
    done

    echo
    echo "=== Installing Flux ======================================================"
    flux check --pre
    flux install
    load_sops_key "$SITE_URL"

    echo
    echo "=== Pointing Flux at the site repository ================================"
    if is_docker_gitea "$SITE_URL"; then
      gitea_connect
      FLUX_SITE_URL="$GITEA_IN_CLUSTER_URL/${SITE_URL#"$LOCAL_SITE_URL"/}"
      FLUX_SITE_URL="${FLUX_SITE_URL%.git}.git"
      FLUX_SITE_USER=$GITEA_ADMIN_USER
      FLUX_SITE_PASSWORD=$GITEA_ADMIN_PASSWORD
      FLUX_SITE_INTERVAL=5s
    else
      FLUX_SITE_URL=$SITE_URL
      FLUX_SITE_USER=$SITE_REPO_USER
      FLUX_SITE_PASSWORD=${SITE_REPO_TOKEN:?set SITE_REPO_TOKEN to a read token for $SITE_URL}
      FLUX_SITE_INTERVAL=1m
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
    echo "=== Waiting for Flux source and the node (up to 30m) ====================="
    kubectl wait "gitrepository/$SITE_REPO" -n "$FLUX_NS" --for=condition=Ready --timeout=5m
    kubectl wait "kustomization/$SITE_REPO" -n "$FLUX_NS" --for=condition=Ready --timeout=5m
    kubectl wait "helmrelease/$HR_NAME" -n "$NAMESPACE" --for=condition=Ready --timeout=30m

    echo
    echo "=== Flux Ready ==========================================================="
    echo "Flux is watching main of $SITE_URL; the node $HR_NAME is installed. Commit to main to change it."
    echo "The loop: docs/versions/2.x/docs/Flux-Dev-Loop.md"
    if [ "$LOGIN" = 1 ]; then
      LOGIN_DIR="$(mktemp -d)"
      site_git "$SITE_URL" clone -q --depth 1 "$SITE_URL.git" "$LOGIN_DIR"
      # decrypted in memory only; the clone holds the encrypted file
      SITE_SECRET="$(SOPS_AGE_KEY_FILE="$(age_key_file "$SITE_URL")" sops decrypt "$LOGIN_DIR/secrets/sops/first-user-secret.yaml")"
      rm -rf "$LOGIN_DIR"
      LOGIN_USER="$(printf '%s' "$SITE_SECRET" | yq 'select(.metadata.namespace == "keycloak") | .stringData.EMAIL')"
      LOGIN_PASSWORD="$(printf '%s' "$SITE_SECRET" | yq 'select(.metadata.namespace == "keycloak") | .stringData.PASSWORD')"
      # the node answers on localhost:5000 through a port-forward of our own; Keycloak may still be starting
      kubectl wait -n "$NAMESPACE" --for=condition=Available deployment/nexus-api --timeout=10m
      kubectl port-forward -n "$NAMESPACE" svc/nexus-api 5000:5000 >/dev/null 2>&1 &
      LOGIN_PF=$!
      for _ in $(seq 30); do
        curl -s -o /dev/null localhost:5000/ && break
        sleep 1
      done
      for attempt in $(seq 30); do
        fncli login --username "$LOGIN_USER" --password "$LOGIN_PASSWORD" && break
        [ "$attempt" -lt 30 ] || { kill "$LOGIN_PF"; die "fncli login did not succeed"; }
        sleep 10
      done
      kill "$LOGIN_PF"
    fi
    ;;

  ###############################################################################
  # STATUS
  ###############################################################################
  status)
    flux get sources git -n "$FLUX_NS"
    flux get kustomizations -n "$FLUX_NS"
    flux get sources helm -n "$NAMESPACE" 2>/dev/null || echo "No HelmRepository objects in $NAMESPACE yet"
    flux get sources chart -n "$NAMESPACE" 2>/dev/null || echo "No HelmChart objects in $NAMESPACE yet"
    flux get helmreleases -n "$NAMESPACE" 2>/dev/null || echo "No HelmRelease objects in $NAMESPACE yet"
    echo
    if helm status "$RELEASE_NAME" -n "$NAMESPACE" >/dev/null 2>&1; then
      helm history "$RELEASE_NAME" -n "$NAMESPACE" --max 5
    else
      echo "No Helm release $RELEASE_NAME in $NAMESPACE yet"
    fi
    ;;

  ###############################################################################
  # DOWN
  ###############################################################################
  down)
    ./scripts/deploy_owner.sh check

    echo "=== Removing Flux ========================================================"
    # flux uninstall drops the finalizers before it deletes the Flux objects, so what the site applied would stay.
    # Deleting the site's Kustomization first makes Flux prune its inventory (the node's HelmRelease, the Secrets,
    # the node config); wait until it is gone, then remove Flux.
    kubectl delete kustomization "$SITE_REPO" -n "$FLUX_NS" --ignore-not-found --timeout=10m
    flux uninstall --silent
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
    # whatever is left; the HelmRelease name differs from RELEASE_NAME, which teardown.sh removes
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
    echo "usage: $0 site|up|status|down|purge|check" >&2
    exit 2
    ;;
esac
