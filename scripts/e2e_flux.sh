#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# The e2e suites' node, deployed the way a site deploys it (ADR 0031, ADR 0032): Docker Gitea holds the site
# repository, Flux installs the chart from it, and the node's operator resources are committed to it.
# Used by fednode/tests/e2e with E2E_DEPLOY=flux; runnable on its own.
#
#   scripts/e2e_flux.sh deploy               # Gitea, Flux, the installation PR merged (unless the HelmRelease is Ready),
#                                            # the experiments database. Safe to rerun.
#   scripts/e2e_flux.sh upgrade VERSION      # this checkout's chart published as VERSION, and a merged site PR pinning it
#   scripts/e2e_flux.sh node-config FILE...  # a merged site PR that makes node-config/e2e hold exactly FILE...
#   scripts/e2e_flux.sh node-config          # a merged site PR that removes node-config/e2e
#   scripts/e2e_flux.sh sensor-interval SECONDS RETRY_SECONDS  # a merged site PR setting the Dagster sensor intervals
#
# Images: the site values pin the dev images (localhost:5001/*:latest, pullPolicy Always), so build them first
# (`mise run images`); `deploy` publishes this checkout's chart as CHART_VERSION.
###############################################################################

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

COMMAND="${1:-}"
shift || true
CHART_VERSION="${FLUX_CHART_VERSION:-0.0.1-dev}"
NODE_CONFIG_DIR=node-config/e2e

source scripts/load_env.sh
source scripts/gitea_lib.sh
source scripts/flux_site_lib.sh
trap site_cleanup EXIT

if [ -x "$ROOT/.venv/bin/fncli" ]; then
  FNCLI="$ROOT/.venv/bin/fncli"
else
  FNCLI="$(command -v fncli || true)"
fi

case "$COMMAND" in
  deploy)
    [ -n "$FNCLI" ] || { echo "fncli is not installed; run mise run setup first" >&2; exit 1; }
    echo "== Docker Gitea"
    ./scripts/gitea_bootstrap.sh
    gitea_connect
    if [ "$(kubectl get helmrelease "$HR_NAME" -n "$NAMESPACE" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)" = True ]; then
      echo "== Flux already installs the node (HelmRelease $HR_NAME Ready)"
    else
      echo "== Publishing the chart as $CHART_VERSION and installing Flux"
      ./scripts/flux.sh publish "$CHART_VERSION"
      ./scripts/flux.sh up
      echo "== Installing the node through the site repository"
      site_install 1
    fi
    kubectl create secret generic gitea-admin -n "$NAMESPACE" \
      --from-literal=password="$GITEA_ADMIN_PASSWORD" \
      --dry-run=client -o yaml | kubectl apply -f -
    echo "== The experiments database (the e2e stand-in dataset)"
    "$FNCLI" experiment deploy
    "$FNCLI" experiment seed demo
    ;;
  upgrade)
    version="${1:?usage: $0 upgrade VERSION}"
    gitea_connect
    ./scripts/flux.sh publish "$version"
    site_upgrade "$version" 1
    ;;
  node-config)
    gitea_connect
    if [ "$#" -gt 0 ]; then
      site_node_config_change e2e-node-config "Site: e2e node resources" "$NODE_CONFIG_DIR" 1 "$@"
    else
      site_node_config_change e2e-node-config-remove "Site: remove the e2e node resources" "$NODE_CONFIG_DIR" 1
    fi
    ;;
  sensor-interval)
    gitea_connect
    site_sensor_interval "${1:?usage: $0 sensor-interval SECONDS RETRY_SECONDS}" "${2:?usage: $0 sensor-interval SECONDS RETRY_SECONDS}" 1
    ;;
  *)
    echo "usage: $0 deploy|upgrade VERSION|node-config [FILE...]|sensor-interval SECONDS RETRY_SECONDS" >&2
    exit 2
    ;;
esac
