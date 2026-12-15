#!/usr/bin/env bash
# Prints the SQL that seeds the demo database (seed.sql, which the Flux path loads through the chart too): a cdm schema
# with one tiny table and an empty results schema. It drops and recreates its own schemas, so it is safe to re-run.
set -euo pipefail
cat "$(dirname "${BASH_SOURCE[0]}")/seed.sql"
