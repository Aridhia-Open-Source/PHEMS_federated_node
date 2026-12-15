#!/usr/bin/env bash
# Prints the SQL that seeds the demo database (seedSql in values.yaml, which the Flux path loads through the chart too): a cdm schema
# with one tiny table and an empty results schema. It drops and recreates its own schemas, so it is safe to re-run.
set -euo pipefail
yq '.dbs.demo.bootstrap.seedSql' "$(dirname "${BASH_SOURCE[0]}")/values.yaml"
