#!/usr/bin/env bash
# Prints the chart version channel of a branch (the suffix before ".N"), nothing for other branches.
# Used by build.yml (the version it publishes) and docs.yml (the latest published version).
case "$1" in
  main) echo rc ;;
  develop) echo beta ;;
  # The dagster prefix stays until the dagster line merges into develop and main
  dagster-main) echo dagster-beta ;;
  dagster-develop) echo dagster-alpha ;;
  # Builds for showing work before an alpha; sites pin the exact version
  dagster-snapshot) echo dagster-snapshot ;;
  actions-sandbox) echo sandbox ;;
esac
