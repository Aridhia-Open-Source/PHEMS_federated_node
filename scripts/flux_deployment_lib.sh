#!/usr/bin/env bash
###############################################################################
# Sourced after load_env.sh and gitea_lib.sh (and gitea_connect): changes to the local Flux deployment repository
# (gitea_admin/fn-deployment in Docker Gitea, made by `mise run flux deployment create`) as a site makes them, through a pull
# request merged into main. Used by flux/examples/demo.sh and scripts/e2e_flux.sh.
###############################################################################

DEPLOYMENT_REPO="${DEPLOYMENT_REPO:-fn-deployment}"
DEPLOYMENT_DIR="${DEPLOYMENT_DIR:-.local/$DEPLOYMENT_REPO}"
FLUX_NS="${FLUX_NS:-flux-system}"
HR_NAME="${HR_NAME:-fn}"
DEPLOYMENT_PIDS=()

deployment_cleanup() {
  for pid in "${DEPLOYMENT_PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
}

deployment_json_body() {
  python3 - "$@" <<'PY'
import json
import sys

print(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2]))))
PY
}

deployment_pr_url() {
  echo "$GITEA_URL/$GITEA_ADMIN_USER/$DEPLOYMENT_REPO/pulls/$1"
}

# deployment_open_pr BRANCH TITLE BODY: the number of the open PR of BRANCH into main, opened if there is none
deployment_open_pr() {
  local branch="$1" title="$2" body="$3" response number
  response="$(gitea_api GET "/repos/$GITEA_ADMIN_USER/$DEPLOYMENT_REPO/pulls?state=open&base=main&head=$GITEA_ADMIN_USER:$branch")"
  number="$(printf '%s' "$response" | python3 -c 'import json, sys; data=json.load(sys.stdin); print(data[0]["number"] if data else "")')"
  if [ -z "$number" ]; then
    response="$(gitea_api POST "/repos/$GITEA_ADMIN_USER/$DEPLOYMENT_REPO/pulls" \
      -d "$(deployment_json_body title "$title" body "$body" head "$branch" base main)")"
    number="$(printf '%s' "$response" | python3 -c 'import json, sys; print(json.load(sys.stdin)["number"])')"
  fi
  echo "$number"
}

deployment_is_merged() {
  gitea_api GET "/repos/$GITEA_ADMIN_USER/$DEPLOYMENT_REPO/pulls/$1" |
    python3 -c 'import json, sys; value=json.load(sys.stdin); print("yes" if value.get("merged") else "no")'
}

deployment_merge_pr() {
  gitea_api POST "/repos/$GITEA_ADMIN_USER/$DEPLOYMENT_REPO/pulls/$1/merge" \
    -d '{"Do":"merge","MergeMessageField":"Merge pull request"}' >/dev/null
}

# deployment_wait_for_merge NUMBER AUTO_MERGE: merge the PR (AUTO_MERGE=1) or wait for a human to, then wait until it is merged
deployment_wait_for_merge() {
  local number="$1" auto="$2"
  if [ "$auto" = 1 ]; then
    deployment_merge_pr "$number"
  elif [ ! -t 0 ]; then
    echo "No terminal is available to wait for a manual merge; rerun with --auto-merge." >&2
    exit 1
  else
    read -r -p "Merge $(deployment_pr_url "$number"), then press Enter: "
  fi
  for _ in $(seq 60); do
    [ "$(deployment_is_merged "$number")" = yes ] && return
    sleep 5
  done
  echo "Timed out waiting for PR #$number to merge" >&2
  exit 1
}

deployment_reconcile() {
  flux reconcile kustomization "$DEPLOYMENT_REPO" -n "$FLUX_NS" --with-source
}

# deployment_checkout BRANCH: the local deployment checkout on BRANCH, fresh from origin/main
deployment_checkout() {
  if [ -n "$(git -C "$DEPLOYMENT_DIR" status --short)" ]; then
    echo "$DEPLOYMENT_DIR has uncommitted changes; refusing to overwrite it" >&2
    exit 1
  fi
  gitea_git -C "$DEPLOYMENT_DIR" fetch -q origin main
  git -C "$DEPLOYMENT_DIR" checkout -q -B "$1" origin/main
}

# deployment_push BRANCH MESSAGE: commit what is staged (if anything) and push BRANCH. Prints "pushed" or "unchanged".
deployment_push() {
  local branch="$1" message="$2"
  if git -C "$DEPLOYMENT_DIR" diff --cached --quiet; then
    git -C "$DEPLOYMENT_DIR" checkout -q main
    echo unchanged
    return
  fi
  git -C "$DEPLOYMENT_DIR" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q -m "$message"
  gitea_git -C "$DEPLOYMENT_DIR" push -q --force-with-lease -u origin "$branch"
  git -C "$DEPLOYMENT_DIR" checkout -q main
  echo pushed
}

# deployment_set_kustomization_entry DIR present|absent: list (or drop) DIR in the deployment's top kustomization.yaml
deployment_set_kustomization_entry() {
  python3 - "$DEPLOYMENT_DIR/kustomization.yaml" "$1" "$2" <<'PY'
import sys
from pathlib import Path

path, entry, state = Path(sys.argv[1]), f"  - {sys.argv[2]}\n", sys.argv[3]
text = path.read_text(encoding="utf-8")
if state == "present" and entry not in text:
    text = text.replace("  - secrets/sops\n", "  - secrets/sops\n" + entry)
if state == "absent":
    text = text.replace(entry, "")
path.write_text(text, encoding="utf-8")
PY
}

# deployment_node_config_change BRANCH TITLE DIR AUTO_MERGE [FILE...]: a PR that makes DIR (in the deployment repository) hold
# exactly FILE..., the node's operator resources, and lists it in kustomization.yaml; no FILE removes DIR. Merged
# (AUTO_MERGE=1, else by a human) and reconciled. Nothing happens when DIR already holds them.
deployment_node_config_change() {
  local branch="$1" title="$2" dir="$3" auto="$4" file
  shift 4
  deployment_checkout "$branch"
  rm -rf "${DEPLOYMENT_DIR:?}/$dir"
  if [ "$#" -gt 0 ]; then
    mkdir -p "$DEPLOYMENT_DIR/$dir"
    printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n' > "$DEPLOYMENT_DIR/$dir/kustomization.yaml"
    for file in "$@"; do
      cp "$file" "$DEPLOYMENT_DIR/$dir/"
      echo "  - $(basename "$file")" >> "$DEPLOYMENT_DIR/$dir/kustomization.yaml"
    done
    deployment_set_kustomization_entry "$dir" present
  else
    deployment_set_kustomization_entry "$dir" absent
  fi
  git -C "$DEPLOYMENT_DIR" add -A .
  if [ "$(deployment_push "$branch" "$title")" = unchanged ]; then
    echo "$DEPLOYMENT_REPO already has $dir as asked"
    return
  fi
  local number
  number="$(deployment_open_pr "$branch" "$title" "Node operator resources in $dir.")"
  echo "PR: $(deployment_pr_url "$number")"
  deployment_wait_for_merge "$number" "$auto"
  deployment_reconcile
}

# deployment_sensor_interval SECONDS RETRY_SECONDS AUTO_MERGE: a PR that sets the default Dagster sensor interval and the
# retry interval in the deployment values, merged and reconciled, then a wait for the upgraded release. The code server
# reads them at start: restart it after.
deployment_sensor_interval() {
  local seconds="$1" retry="$2" auto="$3" branch="sensors-$1-$2" number
  deployment_checkout "$branch"
  SECONDS_="$seconds" RETRY="$retry" yq -i '.fnDagster.sensors.defaults.minIntervalSeconds = (strenv(SECONDS_) | tonumber) |
    .fnDagster.sensors.retryIntervalSeconds = (strenv(RETRY) | tonumber)' "$DEPLOYMENT_DIR/values.yaml"
  git -C "$DEPLOYMENT_DIR" add values.yaml
  if [ "$(deployment_push "$branch" "Deployment: sensor interval ${seconds}s")" = pushed ]; then
    number="$(deployment_open_pr "$branch" "Deployment: sensor interval ${seconds}s" "Sensor interval ${seconds}s, retry ${retry}s.")"
    echo "PR: $(deployment_pr_url "$number")"
    deployment_wait_for_merge "$number" "$auto"
  fi
  deployment_reconcile
  flux reconcile helmrelease "$HR_NAME" -n "$NAMESPACE"
}

# deployment_forward NAMESPACE SERVICE LOCAL_PORT SERVICE_PORT URL: a port-forward for the life of the script, unless URL answers
deployment_forward() {
  local namespace="$1" service="$2" local_port="$3" service_port="$4" url="$5"
  curl -fsS --max-time 2 "$url" >/dev/null 2>&1 && return
  kubectl port-forward -n "$namespace" "svc/$service" "$local_port:$service_port" >/tmp/fn-flux-"$local_port".log 2>&1 &
  DEPLOYMENT_PIDS+=("$!")
  for _ in $(seq 30); do
    curl -fsS --max-time 2 "$url" >/dev/null 2>&1 && return
    sleep 1
  done
  cat /tmp/fn-flux-"$local_port".log >&2 || true
  echo "Timed out starting port-forward for $service" >&2
  exit 1
}

# deployment_wait_for_fn_resources NAMES: wait until every named operator resource in fn-operator is synced
deployment_wait_for_fn_resources() {
  local expected="$1"
  for _ in $(seq 90); do
    if kubectl get gitproviders,nodesecrets,repositories,projects -n fn-operator -o json |
      EXPECTED="$expected" python3 -c '
import json, os, sys
expected = set(os.environ["EXPECTED"].split())
items = json.load(sys.stdin)["items"]
found = {item["metadata"]["name"] for item in items if item.get("status", {}).get("synced") is True}
raise SystemExit(0 if expected <= found else 1)
'; then
      return
    fi
    sleep 2
  done
  kubectl get gitproviders,nodesecrets,repositories,projects -n fn-operator -o wide
  echo "Timed out waiting for the node resources to sync" >&2
  exit 1
}

# deployment_install AUTO_MERGE: merge the installation PR (no longer made: `flux deployment create` installs on main) and wait for the release
# and its deployments. Nothing to merge when main already installs it.
deployment_install() {
  local auto="$1" number
  if gitea_api GET "/repos/$GITEA_ADMIN_USER/$DEPLOYMENT_REPO/contents/helmrelease.yaml?ref=main" >/dev/null 2>&1; then
    echo "main already installs the node"
  else
    number="$(deployment_open_pr demo-install "Deployment: install Federated Node through Flux" \
      "Install the Federated Node from the Flux-managed deployment repository.")"
    echo "Installation PR: $(deployment_pr_url "$number")"
    deployment_wait_for_merge "$number" "$auto"
  fi
  deployment_reconcile
  kubectl wait "helmrelease/$HR_NAME" -n "$NAMESPACE" --for=condition=Ready --timeout=30m
  # The install does not wait for the pods (disableWait), so wait for them here
  kubectl wait deployment --all -n "$NAMESPACE" --for=condition=Available --timeout=15m
  kubectl wait deployment --all -n keycloak --for=condition=Available --timeout=15m
}

# deployment_upgrade VERSION AUTO_MERGE: a PR that pins the HelmRelease to chart VERSION (built with `mise run build`),
# merged and reconciled, then a wait for the upgraded release and its deployments
deployment_upgrade() {
  local version="$1" auto="$2" branch="chart-$1" number
  deployment_checkout "$branch"
  VERSION="$version" yq -i '.spec.chart.spec.version = strenv(VERSION)' "$DEPLOYMENT_DIR/helmrelease.yaml"
  git -C "$DEPLOYMENT_DIR" add helmrelease.yaml
  if [ "$(deployment_push "$branch" "Deployment: chart $version")" = pushed ]; then
    number="$(deployment_open_pr "$branch" "Deployment: chart $version" "Upgrade the node to chart $version.")"
    echo "Upgrade PR: $(deployment_pr_url "$number")"
    deployment_wait_for_merge "$number" "$auto"
  fi
  deployment_reconcile
  for _ in $(seq 360); do
    [ "$(kubectl get helmrelease "$HR_NAME" -n "$NAMESPACE" -o jsonpath='{.status.lastAttemptedRevision}')" = "$version" ] &&
      [ "$(kubectl get helmrelease "$HR_NAME" -n "$NAMESPACE" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')" = True ] && break
    sleep 5
  done
  kubectl wait "helmrelease/$HR_NAME" -n "$NAMESPACE" --for=condition=Ready --timeout=1m
  kubectl wait deployment --all -n "$NAMESPACE" --for=condition=Available --timeout=15m
}
