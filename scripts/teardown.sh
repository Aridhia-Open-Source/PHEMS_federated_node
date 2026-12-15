#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# Teardown - Completely removes deployment and persistent data
###############################################################################

source scripts/load_env.sh

FN_DATA_DIR="${FN_DATA_DIR:-$HOME/.fn/data}"

# Flux would install the node again behind the teardown
./scripts/flux.sh check

echo "=== Terminating tilt sessions =================================================="

if command -v tilt &> /dev/null; then
  if pgrep -f "tilt up" > /dev/null; then
    tilt down
    pkill -f "tilt up"
    echo "Terminated tilt session"
  else
    echo "No tilt sessions found"
  fi
fi

echo
echo "=== Uninstalling deployment =================================================="
helm uninstall $RELEASE_NAME -n $NAMESPACE --ignore-not-found 2>/dev/null || true
echo "Release uninstalled (or didn't exist)"

# Wait for release to be fully deleted from helm state
deadline=$((SECONDS + 30))
while helm list -n $NAMESPACE 2>/dev/null | grep -q "$RELEASE_NAME"; do
  if (( SECONDS >= deadline )); then
    echo "WARNING: Release still in helm state after 30s"
    break
  fi
  sleep 1
done

echo
echo "=== Releasing PVCs held by leftover pods ======================================"
# The Dagster K8sRunLauncher and Pipes create Jobs the release never owned, so
# `helm uninstall` leaves them behind. Their pods keep the kubernetes.io/pvc-protection
# finalizer on every PVC they mount even once Completed osow r Failed, so the PVC sits in
# Terminating, its PV stays Bound instead of going Released, and the claimRef clearing at
# the end of this script never sees it - which is what leaves the next install with a PV
# bound to a claim that no longer exists.
#
# Holders are matched on referencing a PVC rather than on a name or a label, so run
# workers, pipes pods and anything else mounting a claim are all covered. The owning Job
# is what gets deleted where there is one: deleting only the pod leaves the Job
# controller free to make another.
teardown_namespaces=("$NAMESPACE" "${TASK_NAMESPACE:-}" keycloak)

for ns in "${teardown_namespaces[@]}"; do
  [[ -n "$ns" ]] || continue
  kubectl get namespace "$ns" >/dev/null 2>&1 || continue

  # Every Dagster-launched Job first, whether or not it currently has a pod. A run Job
  # whose pod was already garbage collected holds nothing, but it is still free to create
  # one after the scan below has looked - which would re-block the PVC we just freed.
  kubectl delete job -n "$ns" -l dagster/run-id \
    --ignore-not-found --wait=false >/dev/null 2>&1 || true

  holders=$(kubectl get pods -n "$ns" -o json 2>/dev/null | jq -r '
    .items[]
    | select(any(.spec.volumes[]?; has("persistentVolumeClaim")))
    | (.metadata.ownerReferences[]? | select(.kind == "Job") | "job/" + .name)
      // ("pod/" + .metadata.name)
  ' | sort -u)

  if [[ -z "$holders" ]]; then
    echo "$ns: no leftover pods holding a PVC"
    continue
  fi

  echo "$ns: deleting $(echo "$holders" | wc -l) PVC holder(s)"
  echo "$holders" | sed 's/^/  /'
  # Word splitting is what turns the list into separate arguments here.
  # shellcheck disable=SC2086
  kubectl delete -n "$ns" $holders --ignore-not-found --wait=false >/dev/null
done

# The PVCs were deleted by the uninstall above; they only finish once the last holder is
# gone. Waited on rather than assumed, because the claimRef clearing below reads the PV
# phase and would run too early otherwise.
deadline=$((SECONDS + 120))
while :; do
  terminating=""
  for ns in "${teardown_namespaces[@]}"; do
    [[ -n "$ns" ]] || continue
    kubectl get namespace "$ns" >/dev/null 2>&1 || continue
    terminating+=$(kubectl get pvc -n "$ns" -o json 2>/dev/null | jq -r '
      .items[]
      | select(.metadata.deletionTimestamp)
      | .metadata.namespace + "/" + .metadata.name
    ')$'\n'
  done
  terminating=$(echo "$terminating" | grep -v '^$' || true)

  [[ -z "$terminating" ]] && break

  if (( SECONDS >= deadline )); then
    echo "Still Terminating after 120s:"
    echo "$terminating" | sed 's/^/  /'
    echo "Something outside the namespaces above still mounts them. To find it:"
    echo "  kubectl get pods -A -o json | jq -r '.items[]"
    echo "    | select(any(.spec.volumes[]?; has(\"persistentVolumeClaim\")))"
    echo "    | .metadata.namespace + \"/\" + .metadata.name'"
    break
  fi

  sleep 2
done

echo "PVCs released"

echo
echo "=== Clearing local PV data =================================================="
# Before the password secrets below, deliberately: Postgres only reads
# POSTGRES_PASSWORD when initdb creates the data directory, so data that outlives its
# password breaks the next install. If this step fails, the passwords are still there.
#
# Everything under /data except projects/, which belongs to the projects chart
# (its own release and namespace, see projects/README.md) and outlives this one:
# wiping it leaves that release's database pod crash-looping on a missing PV directory.
#
# Deleted from inside the node rather than from the host, because these files belong to
# the uids the containers ran as (postgres is 70) and the host user cannot always
# remove them - which is what used to make this step need sudo.
#
# No $NAMESPACE means an earlier teardown already got to the end, wipe included.
if ! kubectl get nodes >/dev/null 2>&1; then
  echo "No cluster reachable, so nothing was wiped. $FN_DATA_DIR is still on disk:"
  echo "delete it before reinstalling, or keep the password secrets that go with it."
  exit 1
elif ! kubectl get namespace "$NAMESPACE" >/dev/null 2>&1; then
  echo "namespace $NAMESPACE is gone, so an earlier teardown already wiped /data"
else
  echo "wiping /data in the node ($FN_DATA_DIR on the host)"
  kubectl delete pod fn-data-wipe -n "$NAMESPACE" --ignore-not-found >/dev/null 2>&1
  kubectl run fn-data-wipe -n "$NAMESPACE" --rm -i --restart=Never --image=busybox:1.36 --quiet \
    --overrides='{"spec":{"containers":[{"name":"fn-data-wipe","image":"busybox:1.36",
      "command":["sh","-c","find /host -mindepth 1 -maxdepth 1 ! -name projects -exec rm -rf {} + 2>/dev/null; echo remaining entries: $(ls -A /host | wc -l)"],
      "securityContext":{"runAsUser":0},
      "volumeMounts":[{"name":"host","mountPath":"/host"}]}],
      "volumes":[{"name":"host","hostPath":{"path":"/data"}}]}}'
fi

echo
echo "=== Removing chart-generated password secrets ================================"
# Hook resources, so `helm uninstall` leaves them behind.
for ns in "$NAMESPACE" keycloak; do
  kubectl delete secret -n "$ns" -l federatednode.com/generated-password=true \
    --ignore-not-found 2>/dev/null || true
done

# Hook Jobs are untracked too.
for ns in "$NAMESPACE" keycloak; do
  kubectl delete job -n "$ns" nexus-db-init keycloak-db-init dagster-db-init \
    --ignore-not-found 2>/dev/null || true
done

echo
echo "=== Removing dataset credential secrets ======================================"
# Written by nexus-api through the API when a dataset is registered, so the release
# never owned them and `helm uninstall` leaves them. They then outlive both the dataset
# rows and the roles the wipe above removed, and the passwords they hold are the ones
# task pods authenticate with - so a stale one fails a task run rather than the deploy,
# a long way from the cause.
#
# Matched on the labels nexus-api sets, and on the -creds name it derives from the
# dataset host, which is what identifies the ones written before those labels existed.
# Anything Helm manages is left for Helm to remove.
for ns in "${teardown_namespaces[@]}"; do
  [[ -n "$ns" ]] || continue
  kubectl get namespace "$ns" >/dev/null 2>&1 || continue

  stale=$(kubectl get secret -n "$ns" -o json 2>/dev/null | jq -r '
    .items[]
    | select(.metadata.labels["app.kubernetes.io/managed-by"] != "Helm")
    | select(.metadata.labels.type == "database" or (.metadata.name | endswith("-creds")))
    | "secret/" + .metadata.name
  ' | sort -u)

  if [[ -z "$stale" ]]; then
    echo "$ns: no dataset credential secrets left over"
    continue
  fi

  echo "$ns: deleting $(echo "$stale" | wc -l) dataset credential secret(s)"
  echo "$stale" | sed 's/^/  /'
  # shellcheck disable=SC2086
  kubectl delete -n "$ns" $stale --ignore-not-found >/dev/null
done

echo
echo "=== Forcefully deleting namespace ==========================================="
# Namespace may have lingering resources preventing deletion. Force delete with
# grace period 0 to ensure complete cleanup before the next deploy.
for ns in "$NAMESPACE"; do
  if kubectl get namespace "$ns" >/dev/null 2>&1; then
    echo "Force deleting namespace: $ns"
    kubectl delete namespace "$ns" --grace-period=0 --force 2>/dev/null || true

    # Wait for namespace to actually be deleted (up to 30s)
    deadline=$((SECONDS + 30))
    while kubectl get namespace "$ns" >/dev/null 2>&1; do
      if (( SECONDS >= deadline )); then
        echo "WARNING: Namespace $ns still exists after 30s force delete"
        break
      fi
      sleep 1
    done
  fi
done
echo "Namespace cleanup complete"

# After the namespace is gone: its PVCs release the PVs only now
echo
echo "=== Clearing Released PersistentVolumes ==================================="
for pv in $(kubectl get pv -o jsonpath='{range .items[?(@.status.phase=="Released")]}{.metadata.name}{"\n"}{end}' 2>/dev/null); do
  case "$pv" in
    "$RELEASE_NAME"-*)
      echo "Clearing claimRef for $pv"
      kubectl patch pv "$pv" -p '{"spec":{"claimRef":null}}'
      ;;
  esac
done

echo "Persistent volumes cleared"

echo
echo "=== Teardown Complete ======================================================="
echo "All persistent data has been removed."
echo "Run 'mise run cluster down' to delete the cluster."
echo "Run 'mise run cluster up' to create the cluster."
echo "Run 'mise run deploy' to deploy the helm project"
echo

./scripts/deploy_owner.sh release
