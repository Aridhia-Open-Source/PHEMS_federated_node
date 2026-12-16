#!/usr/bin/env bash
# Build every dev image (scripts/build_images.sh) and package the node chart, then push both to the local
# registry. The chart gets a dev version (0.0.0-dev.<UTC timestamp>) that is recorded as FN_CHART_VERSION
# in .generated.env, for Flux's HelmRelease (docs/versions/2.x/docs/Flux-With-Local-Gitea.md).
# The release images are built by `mise run images-release`, not here.
set -euo pipefail

cd "$(dirname "$0")/.."

./scripts/build_images.sh

VERSION="0.0.0-dev.$(date -u +%Y%m%dT%H%M%SZ)"
DIST="$(mktemp -d)"
trap 'rm -rf "$DIST"' EXIT
(cd k8s/federated-node && { helm dependency build || helm dependency update; })
helm package k8s/federated-node --version "$VERSION" --app-version "$VERSION" -d "$DIST"
helm push "$DIST/federated-node-$VERSION.tgz" oci://localhost:5001/charts --plain-http

# Set the key and keep every other line of .generated.env
touch .generated.env
{ grep -v '^FN_CHART_VERSION=' .generated.env || true; echo "FN_CHART_VERSION=$VERSION"; } > .generated.env.tmp
mv .generated.env.tmp .generated.env
echo "Chart $VERSION pushed; FN_CHART_VERSION=$VERSION is in .generated.env"
