#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# A deployment repository's files: a deployment template (a git URL or a local folder) with an optional overlay folder laid on top.
# The template's install lines (helmrelease.yaml and the Secrets in kustomization.yaml) are switched on, as the
# template's install pull request would.
#
# Usage: ./scripts/deployment_template.sh <template> DEST [OVERLAY]   # DEST is replaced; it has no .git
###############################################################################

TEMPLATE="${1:?usage: $0 <template: git URL or folder> DEST [OVERLAY]}"
DEST="${2:?usage: $0 <template: git URL or folder> DEST [OVERLAY]}"
OVERLAY="${3:-}"

rm -rf "$DEST"
if [ -d "$TEMPLATE" ]; then
  mkdir -p "$DEST"
  cp -r "$TEMPLATE"/. "$DEST"/
  rm -rf "$DEST/.git"
else
  git clone -q --depth 1 "$TEMPLATE" "$DEST"
  rm -rf "$DEST/.git"
fi
[ -z "$OVERLAY" ] || cp -r "$OVERLAY"/. "$DEST"/
sed -i -e 's/^  # - helmrelease.yaml$/  - helmrelease.yaml/' -e 's/^  # - secrets\/sops$/  - secrets\/sops/' "$DEST/kustomization.yaml"
