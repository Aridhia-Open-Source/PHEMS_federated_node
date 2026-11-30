#!/usr/bin/env bash
# Move nexus/api/app/clients/run_resources.py and secret_store.py into nexus/api/app/helpers/. Imports, mock-patch
# strings and doc paths are rewritten. clients/keycloak.py stays where it is.
#
# Re-runnable on any branch: every rewrite is a no-op once applied. A file that exists in both places is left where
# it is and listed at the end (exit 1).
#
# usage: scripts/moves/api-helpers-moves.sh
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

MODULES=(run_resources secret_store)
FROM=nexus/api/app/clients
TO=nexus/api/app/helpers
CONFLICTS="$(mktemp)"
FILES="$(mktemp)"
trap 'rm -f "$CONFLICTS" "$FILES"' EXIT

# --- 1. move the files ---------------------------------------------------------------------------------------------
for module in "${MODULES[@]}"; do
    [[ -f "$FROM/$module.py" ]] || continue
    if [[ -e "$TO/$module.py" ]]; then
        echo "$FROM/$module.py" >> "$CONFLICTS"
        continue
    fi
    mkdir -p "$TO"
    git mv "$FROM/$module.py" "$TO/$module.py"
done

# --- 2. rewrite the references -------------------------------------------------------------------------------------
MOVED_MODULES="$(IFS='|'; echo "${MODULES[*]}")"
export MOVED_MODULES

# project/plans/ describes these moves and scripts/moves/ holds the patterns, so neither is rewritten.
git ls-files -z -- . ':!scripts/moves' ':!project/plans' ':!nexus/ui' ':!nexus/api/openapi.json' ':!*.lock' > "$FILES"

python3 -I - "$FILES" <<'PY'
import os
import re
import sys
from pathlib import Path

MODULES = os.environ["MOVED_MODULES"]
MODULE_NAMES = set(MODULES.split("|"))
IMPORT_FROM_CLIENTS = re.compile(r"^([ \t]*)from app\.clients import (\(([^)]*)\)|([^\n(]+))", re.M)
RULES = [
    # dotted module paths: imports and mock.patch strings
    (re.compile(rf"(?<![\w.])app\.clients\.({MODULES})\b"), r"app.helpers.\1"),
    # file paths in docs and comments
    (re.compile(rf"nexus/api/app/clients/({MODULES})\.py"), r"nexus/api/app/helpers/\1.py"),
    (re.compile(rf"(?<![\w/.])app/clients/({MODULES})\.py"), r"app/helpers/\1.py"),
]


def from_clients(match: re.Match) -> str:
    """`from app.clients import run_resources, keycloak` splits into `from app.helpers import ...` and the rest."""
    indent = match.group(1)
    raw = match.group(3) if match.group(3) is not None else match.group(4)
    if "#" in raw:
        return match.group(0)
    names = [name.strip() for name in re.split(r"[,\n]", raw) if name.strip()]
    moved = [name for name in names if name.split()[0] in MODULE_NAMES]
    if not moved:
        return match.group(0)
    rest = [name for name in names if name not in moved]
    lines = [f"{indent}from app.helpers import {', '.join(moved)}"]
    if rest:
        lines.append(f"{indent}from app.clients import {', '.join(rest)}")
    return "\n".join(lines)


for name in Path(sys.argv[1]).read_bytes().decode().split("\0"):
    if not name:
        continue
    path = Path(name)
    try:
        text = path.read_text()
    except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
        continue
    fixed = text
    if name.startswith("nexus/api/") and name.endswith(".py"):
        fixed = IMPORT_FROM_CLIENTS.sub(from_clients, fixed)
    for pattern, replacement in RULES:
        fixed = pattern.sub(replacement, fixed)
    if fixed != text:
        path.write_text(fixed)
PY

# --- report ---------------------------------------------------------------------------------------------------------
left="$(git grep -nE "app\.clients(\.| import .*)\b(${MOVED_MODULES})\b" -- nexus/api || true)"
if [[ -n "$left" ]]; then
    echo "Still importing a moved module from app.clients (check by hand):" >&2
    echo "$left" >&2
fi
if [[ -s "$CONFLICTS" ]]; then
    echo "Left where they were (also exist in $TO), merge by hand:" >&2
    cat "$CONFLICTS" >&2
    exit 1
fi
echo "moved ${MOVED_MODULES//|/, } to $TO/"
