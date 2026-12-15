#!/usr/bin/env bash
###############################################################################
# Sourced after load_env.sh and gitea_lib.sh (and gitea_connect): changes to the local Flux site repository
# (gitea_admin/fn-site in Docker Gitea, made by `mise run flux site create`) as a site makes them, through a pull
# request merged into main. Used by flux/examples/demo.sh and scripts/e2e_flux.sh.
###############################################################################

SITE_REPO="${SITE_REPO:-fn-site}"
SITE_DIR="${SITE_DIR:-.local/$SITE_REPO}"
FLUX_NS="${FLUX_NS:-flux-system}"
HR_NAME="${HR_NAME:-fn}"
SITE_PIDS=()

site_cleanup() {
  for pid in "${SITE_PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
}

site_json_body() {
  python3 - "$@" <<'PY'
import json
import sys

print(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2]))))
PY
}

site_pr_url() {
  echo "$GITEA_URL/$GITEA_ADMIN_USER/$SITE_REPO/pulls/$1"
}

# site_open_pr BRANCH TITLE BODY: the number of the open PR of BRANCH into main, opened if there is none
site_open_pr() {
  local branch="$1" title="$2" body="$3" response number
  response="$(gitea_api GET "/repos/$GITEA_ADMIN_USER/$SITE_REPO/pulls?state=open&base=main&head=$GITEA_ADMIN_USER:$branch")"
  number="$(printf '%s' "$response" | python3 -c 'import json, sys; data=json.load(sys.stdin); print(data[0]["number"] if data else "")')"
  if [ -z "$number" ]; then
    response="$(gitea_api POST "/repos/$GITEA_ADMIN_USER/$SITE_REPO/pulls" \
      -d "$(site_json_body title "$title" body "$body" head "$branch" base main)")"
    number="$(printf '%s' "$response" | python3 -c 'import json, sys; print(json.load(sys.stdin)["number"])')"
  fi
  echo "$number"
}

site_is_merged() {
  gitea_api GET "/repos/$GITEA_ADMIN_USER/$SITE_REPO/pulls/$1" |
    python3 -c 'import json, sys; value=json.load(sys.stdin); print("yes" if value.get("merged") else "no")'
}

site_merge_pr() {
  gitea_api POST "/repos/$GITEA_ADMIN_USER/$SITE_REPO/pulls/$1/merge" \
    -d '{"Do":"merge","MergeMessageField":"Merge pull request"}' >/dev/null
}

# site_wait_for_merge NUMBER AUTO_MERGE: merge the PR (AUTO_MERGE=1) or wait for a human to, then wait until it is merged
site_wait_for_merge() {
  local number="$1" auto="$2"
  if [ "$auto" = 1 ]; then
    site_merge_pr "$number"
  elif [ ! -t 0 ]; then
    echo "No terminal is available to wait for a manual merge; rerun with --auto-merge." >&2
    exit 1
  else
    read -r -p "Merge $(site_pr_url "$number"), then press Enter: "
  fi
  for _ in $(seq 60); do
    [ "$(site_is_merged "$number")" = yes ] && return
    sleep 5
  done
  echo "Timed out waiting for PR #$number to merge" >&2
  exit 1
}

site_reconcile() {
  flux reconcile kustomization "$SITE_REPO" -n "$FLUX_NS" --with-source
}

# site_checkout BRANCH: the local site checkout on BRANCH, fresh from origin/main
site_checkout() {
  if [ -n "$(git -C "$SITE_DIR" status --short)" ]; then
    echo "$SITE_DIR has uncommitted changes; refusing to overwrite it" >&2
    exit 1
  fi
  gitea_git -C "$SITE_DIR" fetch -q origin main
  git -C "$SITE_DIR" checkout -q -B "$1" origin/main
}

# site_push BRANCH MESSAGE: commit what is staged (if anything) and push BRANCH. Prints "pushed" or "unchanged".
site_push() {
  local branch="$1" message="$2"
  if git -C "$SITE_DIR" diff --cached --quiet; then
    git -C "$SITE_DIR" checkout -q main
    echo unchanged
    return
  fi
  git -C "$SITE_DIR" -c user.name=fn-dev -c user.email=fn-dev@example.org commit -q -m "$message"
  gitea_git -C "$SITE_DIR" push -q --force-with-lease -u origin "$branch"
  git -C "$SITE_DIR" checkout -q main
  echo pushed
}

# site_set_kustomization_entry DIR present|absent: list (or drop) DIR in the site's top kustomization.yaml
site_set_kustomization_entry() {
  python3 - "$SITE_DIR/kustomization.yaml" "$1" "$2" <<'PY'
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

# site_node_config_change BRANCH TITLE DIR AUTO_MERGE [FILE...]: a PR that makes DIR (in the site repository) hold
# exactly FILE..., the node's operator resources, and lists it in kustomization.yaml; no FILE removes DIR. Merged
# (AUTO_MERGE=1, else by a human) and reconciled. Nothing happens when DIR already holds them.
site_node_config_change() {
  local branch="$1" title="$2" dir="$3" auto="$4" file
  shift 4
  site_checkout "$branch"
  rm -rf "${SITE_DIR:?}/$dir"
  if [ "$#" -gt 0 ]; then
    mkdir -p "$SITE_DIR/$dir"
    printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n' > "$SITE_DIR/$dir/kustomization.yaml"
    for file in "$@"; do
      cp "$file" "$SITE_DIR/$dir/"
      echo "  - $(basename "$file")" >> "$SITE_DIR/$dir/kustomization.yaml"
    done
    site_set_kustomization_entry "$dir" present
  else
    site_set_kustomization_entry "$dir" absent
  fi
  git -C "$SITE_DIR" add -A .
  if [ "$(site_push "$branch" "$title")" = unchanged ]; then
    echo "$SITE_REPO already has $dir as asked"
    return
  fi
  local number
  number="$(site_open_pr "$branch" "$title" "Node operator resources in $dir.")"
  echo "PR: $(site_pr_url "$number")"
  site_wait_for_merge "$number" "$auto"
  site_reconcile
}

# site_sensor_interval SECONDS RETRY_SECONDS AUTO_MERGE: a PR that sets the default Dagster sensor interval and the
# retry interval in the site values, merged and reconciled, then a wait for the upgraded release. The code server
# reads them at start: restart it after.
site_sensor_interval() {
  local seconds="$1" retry="$2" auto="$3" branch="sensors-$1-$2" number
  site_checkout "$branch"
  SECONDS_="$seconds" RETRY="$retry" yq -i '.fnDagster.sensors.defaults.minIntervalSeconds = (strenv(SECONDS_) | tonumber) |
    .fnDagster.sensors.retryIntervalSeconds = (strenv(RETRY) | tonumber)' "$SITE_DIR/values.yaml"
  git -C "$SITE_DIR" add values.yaml
  if [ "$(site_push "$branch" "Site: sensor interval ${seconds}s")" = pushed ]; then
    number="$(site_open_pr "$branch" "Site: sensor interval ${seconds}s" "Sensor interval ${seconds}s, retry ${retry}s.")"
    echo "PR: $(site_pr_url "$number")"
    site_wait_for_merge "$number" "$auto"
  fi
  site_reconcile
  flux reconcile helmrelease "$HR_NAME" -n "$NAMESPACE"
}

# site_forward NAMESPACE SERVICE LOCAL_PORT SERVICE_PORT URL: a port-forward for the life of the script, unless URL answers
site_forward() {
  local namespace="$1" service="$2" local_port="$3" service_port="$4" url="$5"
  curl -fsS --max-time 2 "$url" >/dev/null 2>&1 && return
  kubectl port-forward -n "$namespace" "svc/$service" "$local_port:$service_port" >/tmp/fn-flux-"$local_port".log 2>&1 &
  SITE_PIDS+=("$!")
  for _ in $(seq 30); do
    curl -fsS --max-time 2 "$url" >/dev/null 2>&1 && return
    sleep 1
  done
  cat /tmp/fn-flux-"$local_port".log >&2 || true
  echo "Timed out starting port-forward for $service" >&2
  exit 1
}

# site_wait_for_fn_resources NAMES: wait until every named operator resource in fn-operator is synced
site_wait_for_fn_resources() {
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

# site_install AUTO_MERGE: merge the installation PR (no longer made: `flux site create` installs on main) and wait for the release
# and its deployments. Nothing to merge when main already installs it.
site_install() {
  local auto="$1" number
  if gitea_api GET "/repos/$GITEA_ADMIN_USER/$SITE_REPO/contents/helmrelease.yaml?ref=main" >/dev/null 2>&1; then
    echo "main already installs the node"
  else
    number="$(site_open_pr demo-install "Site: install Federated Node through Flux" \
      "Install the Federated Node from the Flux-managed site repository.")"
    echo "Installation PR: $(site_pr_url "$number")"
    site_wait_for_merge "$number" "$auto"
  fi
  site_reconcile
  kubectl wait "helmrelease/$HR_NAME" -n "$NAMESPACE" --for=condition=Ready --timeout=30m
  # The install does not wait for the pods (disableWait), so wait for them here
  kubectl wait deployment --all -n "$NAMESPACE" --for=condition=Available --timeout=15m
  kubectl wait deployment --all -n keycloak --for=condition=Available --timeout=15m
}

# site_upgrade VERSION AUTO_MERGE: a PR that pins the HelmRelease to chart VERSION (built with `mise run build`),
# merged and reconciled, then a wait for the upgraded release and its deployments
site_upgrade() {
  local version="$1" auto="$2" branch="chart-$1" number
  site_checkout "$branch"
  VERSION="$version" yq -i '.spec.chart.spec.version = strenv(VERSION)' "$SITE_DIR/helmrelease.yaml"
  git -C "$SITE_DIR" add helmrelease.yaml
  if [ "$(site_push "$branch" "Site: chart $version")" = pushed ]; then
    number="$(site_open_pr "$branch" "Site: chart $version" "Upgrade the node to chart $version.")"
    echo "Upgrade PR: $(site_pr_url "$number")"
    site_wait_for_merge "$number" "$auto"
  fi
  site_reconcile
  for _ in $(seq 360); do
    [ "$(kubectl get helmrelease "$HR_NAME" -n "$NAMESPACE" -o jsonpath='{.status.lastAttemptedRevision}')" = "$version" ] &&
      [ "$(kubectl get helmrelease "$HR_NAME" -n "$NAMESPACE" -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')" = True ] && break
    sleep 5
  done
  kubectl wait "helmrelease/$HR_NAME" -n "$NAMESPACE" --for=condition=Ready --timeout=1m
  kubectl wait deployment --all -n "$NAMESPACE" --for=condition=Available --timeout=15m
}
