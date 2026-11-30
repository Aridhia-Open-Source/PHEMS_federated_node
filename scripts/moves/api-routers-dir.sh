#!/usr/bin/env bash
# Move the nexus-api routers into nexus/api/app/routers/: every app/*_api.py, plus app/projects/ and app/globals/
# as subfolders (app/routers/projects/, app/routers/globals/). Imports, mock-patch strings and path mentions are
# rewritten. app/__init__.py's `routers()` is renamed `list_routers()` so the name is free for the folder.
#
# Re-runnable on any branch: files are moved one by one (so routers a branch added later are caught) and every
# rewrite is a no-op once applied. A file that exists in both places is left where it is and listed at the end (exit 1).
#
# usage: scripts/moves/api-routers-dir.sh
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

API=nexus/api/app
ROUTERS=$API/routers
CONFLICTS="$(mktemp)"
trap 'rm -f "$CONFLICTS"' EXIT

# --- 1. move the tracked files -------------------------------------------------------------------------------------
{ git ls-files -z ":(glob)$API/*_api.py"; git ls-files -z "$API/projects" "$API/globals"; } \
    | while IFS= read -r -d '' file; do
    dest="$ROUTERS/${file#"$API"/}"
    if [[ -e "$dest" ]]; then
        echo "$file" >> "$CONFLICTS"
        continue
    fi
    mkdir -p "$(dirname "$dest")"
    git mv "$file" "$dest"
done
for dir in projects globals; do
    [[ -d "$API/$dir" ]] && find "$API/$dir" -name __pycache__ -type d -prune -exec rm -rf {} + && find "$API/$dir" -depth -type d -empty -delete
done
if [[ ! -f "$ROUTERS/__init__.py" ]]; then
    : > "$ROUTERS/__init__.py"
    git add "$ROUTERS/__init__.py"
fi

# --- 2. rewrite the references -------------------------------------------------------------------------------------
# The top-level router modules, e.g. auth_api|dagster_api|healthcheck_api
ROUTER_MODULES="$(cd "$ROUTERS" && ls ./*_api.py | sed 's|^\./||; s|\.py$||' | paste -sd'|')"
export ROUTER_MODULES

# project/plans/ describes these moves and scripts/moves/ holds the patterns, so neither is rewritten.
FILES="$(mktemp)"
trap 'rm -f "$CONFLICTS" "$FILES"' EXIT
git ls-files -z -- . ':!scripts/moves' ':!project/plans' ':!nexus/ui' ':!nexus/api/openapi.json' ':!*.lock' > "$FILES"

python3 -I - "$FILES" <<'PY'
import os
import re
import sys
from pathlib import Path

MODULES = os.environ["ROUTER_MODULES"]
MODULE_NAMES = set(MODULES.split("|"))
IMPORT_FROM_APP = re.compile(r"^([ \t]*)from app import (\(([^)]*)\)|([^\n(]+))", re.M)
RULES = [
    # dotted module paths: imports and mock.patch strings
    (re.compile(r"(?<![\w.])app\.(projects|globals)\b"), r"app.routers.\1"),
    (re.compile(rf"(?<![\w.])app\.({MODULES})\b"), r"app.routers.\1"),
    # file paths in docs and comments
    (re.compile(r"nexus/api/app/(projects|globals)/"), r"nexus/api/app/routers/\1/"),
    (re.compile(rf"nexus/api/app/({MODULES})\.py"), r"nexus/api/app/routers/\1.py"),
    (re.compile(r"(?<![\w/.])app/(projects|globals)/"), r"app/routers/\1/"),
    (re.compile(rf"(?<![\w/.])app/({MODULES})\.py"), r"app/routers/\1.py"),
]
# The routers() function of app/__init__.py is list_routers(); grants_api.routers is another thing and stays
RENAMES = [
    (re.compile(r"^def routers\(\)", re.M), "def list_routers()"),
    (re.compile(r"(?<![\w.])routers\(\)"), "list_routers()"),
    (re.compile(r"""(app_module, )(["'])routers\2"""), r"\1\2list_routers\2"),
]


def from_app(match: re.Match) -> str:
    """`from app import <router modules>` becomes `from app.routers import ...`; the `routers` function is renamed."""
    indent = match.group(1)
    raw = match.group(3) if match.group(3) is not None else match.group(4)
    if "#" in raw:
        return match.group(0)
    names = [name.strip() for name in re.split(r"[,\n]", raw) if name.strip()]
    renamed = ["list_routers" if name == "routers" else name for name in names]
    routers = [name for name in renamed if name.split()[0] in MODULE_NAMES]
    rest = [name for name in renamed if name not in routers]
    if not routers and renamed == names:
        return match.group(0)
    lines = []
    if routers:
        lines.append(f"{indent}from app.routers import {', '.join(routers)}")
    if rest:
        lines.append(f"{indent}from app import {', '.join(rest)}")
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
        for pattern, replacement in RENAMES:
            fixed = pattern.sub(replacement, fixed)
        fixed = IMPORT_FROM_APP.sub(from_app, fixed)
    for pattern, replacement in RULES:
        fixed = pattern.sub(replacement, fixed)
    if fixed != text:
        path.write_text(fixed)
PY

# --- report ---------------------------------------------------------------------------------------------------------
left="$(git grep -nE 'from app import .*(\b[a-z_]+_api\b|\brouters\b)' -- nexus/api || true)"
if [[ -n "$left" ]]; then
    echo "Still importing a router from \`app\` (check by hand):" >&2
    echo "$left" >&2
fi
if [[ -s "$CONFLICTS" ]]; then
    echo "Left where they were (also exist under $ROUTERS), merge by hand:" >&2
    cat "$CONFLICTS" >&2
    exit 1
fi
echo "routers are in $ROUTERS/"
