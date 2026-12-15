#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# The dev site repository's files: the public site template with site-example/kind/ laid over it (the kind registry,
# the dev release name, the dev values), and the release and the Secrets listed for Flux.
#
# Usage: ./scripts/site_template.sh DEST   # DEST is replaced; it has no .git
###############################################################################

TEMPLATE_URL=https://github.com/Aridhia-Open-Source/phems-deployment-template
DEST="${1:?usage: $0 DEST}"

rm -rf "$DEST"
git clone -q --depth 1 "$TEMPLATE_URL" "$DEST"
rm -rf "$DEST/.git"
cp -r site-example/kind/. "$DEST/"
sed -i -e 's/^  # - helmrelease.yaml$/  - helmrelease.yaml/' -e 's/^  # - secrets\/sops$/  - secrets\/sops/' "$DEST/kustomization.yaml"
