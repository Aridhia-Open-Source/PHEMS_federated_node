#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# The e2e suites' node, deployed the way a site deploys it (ADR 0031, ADR 0032): Docker Gitea holds the deployment repository, Flux installs the chart from it, and the node's operator resources are committed to it.
# Used by fednode/tests/e2e with E2E_DEPLOY=flux; runnable on its own.
#
#   scripts/e2e_flux.sh deploy               # Gitea, Flux, the installation PR merged (unless the HelmRelease is Ready),
#                                            # the projects database. Safe to rerun.
#   scripts/e2e_flux.sh upgrade              # a new build of this checkout (scripts/build.sh), and a merged deployment PR pinning its chart version
#   scripts/e2e_flux.sh node-config FILE...  # a merged deployment PR that makes node-config/e2e hold exactly FILE...
#   scripts/e2e_flux.sh node-config          # a merged deployment PR that removes node-config/e2e
#   scripts/e2e_flux.sh sensor-interval SECONDS RETRY_SECONDS  # a merged deployment PR setting the Dagster sensor intervals
#
# Images: the deployment values pin the dev images (localhost:5001/*:latest, pullPolicy Always); `deploy` and `upgrade` run
# scripts/build.sh, which builds them and pushes this checkout's chart as FN_CHART_VERSION (in .generated.env).
###############################################################################

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

COMMAND="${1:-}"
shift || true
NODE_CONFIG_DIR=node-config/e2e

source scripts/load_env.sh
source scripts/gitea_lib.sh
source scripts/flux_deployment_lib.sh
trap deployment_cleanup EXIT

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
      echo "== Building the images and the chart, and installing Flux"
      ./scripts/build.sh
      set -a; . ./.generated.env; set +a
      ./scripts/flux.sh up
      echo "== Installing the node through the deployment repository"
      deployment_install 1
    fi
    kubectl create secret generic gitea-admin -n "$NAMESPACE" \
      --from-literal=password="$GITEA_ADMIN_PASSWORD" \
      --dry-run=client -o yaml | kubectl apply -f -
    echo "== The projects database (the e2e stand-in dataset)"
    "$FNCLI" project deploy
    "$FNCLI" project seed demo
    ;;
  upgrade)
    gitea_connect
    ./scripts/build.sh
    set -a; . ./.generated.env; set +a
    deployment_upgrade "$FN_CHART_VERSION" 1
    ;;
  node-config)
    gitea_connect
    if [ "$#" -gt 0 ]; then
      deployment_node_config_change e2e-node-config "Deployment: e2e node resources" "$NODE_CONFIG_DIR" 1 "$@"
    else
      deployment_node_config_change e2e-node-config-remove "Deployment: remove the e2e node resources" "$NODE_CONFIG_DIR" 1
    fi
    ;;
  sensor-interval)
    gitea_connect
    deployment_sensor_interval "${1:?usage: $0 sensor-interval SECONDS RETRY_SECONDS}" "${2:?usage: $0 sensor-interval SECONDS RETRY_SECONDS}" 1
    ;;
  *)
    echo "usage: $0 deploy|upgrade VERSION|node-config [FILE...]|sensor-interval SECONDS RETRY_SECONDS" >&2
    exit 2
    ;;
esac
