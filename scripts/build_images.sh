#!/usr/bin/env bash
# Build the dev images with docker buildx bake and push them to the local registry (tagged latest).
#   scripts/build_images.sh                       the node's images and every project's
#   scripts/build_images.sh nexus-api-fn demo-fn  just those bake targets
# The release images are built by `mise run images-release`, not here.
set -euo pipefail
shopt -s nullglob

cd "$(dirname "$0")/.."

FILES=(
  -f docker-bake.hcl
)
TARGETS=(
  default   # the node's own images, see docker-bake.hcl
)
for file in projects/*/docker-bake.hcl projects/*/build/docker-bake.hcl; do
  # Skip a project whose build context is not checked out
  context="$(sed -n 's/^ *context *= *"\(.*\)".*/\1/p' "$file")"
  [[ -d "$context" ]] || continue
  FILES+=(-f "$file")
  # Bake groups of different files do not merge, so `default` holds only the node's images:
  # each project's target is named here
  TARGETS+=("$(echo "$file" | cut -d/ -f2)-fn")
done

# Named targets replace the full list; every file is still loaded, since a target may be a project's
if [[ $# -gt 0 ]]; then
  TARGETS=("$@")
fi

# CUSTOM_CA_FILE (optional, from .dev.env): given to the Dockerfiles as the BuildKit secret
# proxy_ca, for builds behind a TLS-inspecting proxy.
SECRET_ARGS=()
if [[ -n "${CUSTOM_CA_FILE:-}" ]]; then
  SECRET_ARGS=(--set "*.secrets=id=proxy_ca,src=$(realpath "$CUSTOM_CA_FILE")")
fi

docker buildx bake \
  "${FILES[@]}" \
  ${SECRET_ARGS[@]+"${SECRET_ARGS[@]}"} \
  "${TARGETS[@]}" \
  --push
