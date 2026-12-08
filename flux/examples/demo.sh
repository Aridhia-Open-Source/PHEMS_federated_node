#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# Reproducible Flux/Gitea demo.
#
# By default this script creates the two visible Gitea pull requests and pauses
# for a human to merge each one. Pass --auto-merge for an unattended demo.
###############################################################################

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

AUTO_MERGE=0
CHART_VERSION="${FLUX_DEMO_CHART_VERSION:-0.0.1-dev}"
SITE_REPO="${SITE_REPO:-fn-site}"
RESOURCES_BRANCH="${RESOURCES_BRANCH:-bootstrap-demo-resources}"
GITEA_LOCAL_URL="${GITEA_LOCAL_URL:-http://localhost:4000}"

usage() {
  cat <<'EOF'
Usage: flux/examples/demo.sh [--auto-merge]

Creates the complete local Flux demo:
  - kind cluster and local chart image
  - external Docker Gitea and Actions runner
  - Flux GitRepository/Kustomization
  - installation PR for the site repository
  - project/resources PR for the demo repositories
  - experiment database and seed data

Without --auto-merge, stop at each PR and merge it in Gitea before continuing.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --auto-merge) AUTO_MERGE=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; usage >&2; exit 2 ;;
  esac
done

source scripts/load_env.sh
source scripts/gitea_lib.sh
source scripts/flux_site_lib.sh

if [ -x "$ROOT/.venv/bin/fncli" ]; then
  FNCLI="$ROOT/.venv/bin/fncli"
else
  FNCLI="$(command -v fncli || true)"
fi
[ -n "$FNCLI" ] || { echo "fncli is not installed; run mise run setup first" >&2; exit 1; }

trap site_cleanup EXIT

echo "== Preparing kind, chart dependencies and images"
mise run cluster up
mise run helm deps
mise run images

echo "== Starting external Gitea and Actions runner"
mise run gitea-bootstrap
gitea_connect

echo "== Publishing the chart and installing Flux"
mise run flux publish "$CHART_VERSION"
mise run flux up

echo "== Creating the installation pull request"
site_install "$AUTO_MERGE"

echo "== Starting local API, Dagster and Keycloak port-forwards"
site_forward fn nexus-api 5000 5000 http://localhost:5000/health_check
site_forward fn fn-dev-dagster-webserver 3000 80 http://localhost:3000
site_forward keycloak keycloak 8080 80 http://localhost:8080

echo "== Deploying and seeding the demo database"
export GITEA_LOCAL_URL
"$FNCLI" experiment deploy
"$FNCLI" experiment seed demo
kubectl create secret generic gitea-admin -n fn \
  --from-literal=password="$GITEA_ADMIN_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f -

echo "== The project/resources pull request"
echo "The operator will reconcile the project after this PR merges."
site_node_config_change "$RESOURCES_BRANCH" "Site: bootstrap demo Nexus resources" node-config "$AUTO_MERGE" \
  flux/examples/site/node-config/*.yaml
"$FNCLI" gitea setup -f flux/examples/site/node-config/gitea.yaml \
  -f flux/examples/site/node-config/demo.yaml
site_wait_for_fn_resources "gitea-local demo-trigger-repo-creds demo-results-repo-creds demo-trigger-repo demo-results-repo demo-gitea"

echo
echo "Flux and Nexus setup completed. Site: $GITEA_URL/$GITEA_ADMIN_USER/$SITE_REPO"
echo "Run ./flux/examples/run-demo.sh to start sensors and run the trigger PR."
