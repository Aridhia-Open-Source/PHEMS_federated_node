#!/usr/bin/env bash
# Move the shared fednode package from nexus/fednode/ to fednode/ at the repo root and rewrite every path that
# points at it. Pure move: the import name stays `fednode`, no code changes.
#
# Re-runnable on any branch: files are moved one by one (so files a branch added under nexus/fednode/ later are
# caught, and files already moved are left alone), and every rewrite is a no-op once applied.
# A file that exists in both places is left where it is and listed at the end (exit 1) for a manual merge.
#
# usage: scripts/moves/fednode-root.sh
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

SRC=nexus/fednode
DST=fednode
MOVED="$(mktemp)"
CONFLICTS="$(mktemp)"
trap 'rm -f "$MOVED" "$CONFLICTS"' EXIT

# --- 1. move the tracked files -------------------------------------------------------------------------------------
if [[ -d "$SRC" ]]; then
    git ls-files -z "$SRC" | while IFS= read -r -d '' file; do
        dest="$DST/${file#"$SRC"/}"
        if [[ -e "$dest" ]]; then
            echo "$file" >> "$CONFLICTS"
            continue
        fi
        mkdir -p "$(dirname "$dest")"
        git mv "$file" "$dest"
        echo "$dest" >> "$MOVED"
    done
    find "$SRC" -name __pycache__ -type d -prune -exec rm -rf {} +
    find "$SRC" -depth -type d -empty -delete
fi

# --- 2. paths relative to a nexus component (nexus/api and friends): one more `../` now ----------------------------
# Must run before step 3. The lookbehind keeps `../../fednode` (already done) and `a/../fednode` out.
RELATIVE='(?<![./\w])\.\./fednode(?!\w)'
{ git grep -lzI -e '\.\./fednode' -- ':(glob)nexus/*/*' || true; } | while IFS= read -r -d '' file; do
    perl -0pi -e "s{$RELATIVE}{../../fednode}g" "$file"
done
# mise.toml: the lines that run from a nexus component (the dagster line is relative to dagster/, which is unchanged)
perl -pi -e "if (/-C nexus\/[a-z]+ /) { s{$RELATIVE}{../../fednode}g }" mise.toml

# --- 3. every other mention of the old path ------------------------------------------------------------------------
# project/plans/ describes this move and scripts/moves/ holds these patterns, so neither is rewritten.
{ git grep -lzI -e 'nexus/fednode' -e '"nexus" / "fednode"' -- . ':!scripts/moves' ':!project/plans' || true; } \
    | while IFS= read -r -d '' file; do
    perl -0pi -e 's{"nexus" / "fednode"}{"fednode"}g; s{nexus/fednode(?!\w)}{fednode}g' "$file"
done

# --- 3b. PYTHONPATH entries that held the package by its parent folder: fednode is now under the repo root -----------
# e.g. PYTHONPATH=/app/nexus/operator:/app/nexus (the folder that held nexus/fednode) becomes ...:/app
{ git grep -lzI -e '/app/nexus' -- . ':!scripts/moves' ':!project/plans' || true; } | while IFS= read -r -d '' file; do
    perl -pi -e 's{(PYTHONPATH[=\s\x22\x27]*(?:[^\s\x22\x27:\\]+:)*)/app/nexus(?=[\x22\x27\s\\]|$)}{$1/app}g' "$file"
done

# --- 4. paths inside the moved files that count directories up: the repo root is one level closer ----------------
# Only the files moved by this run, so a second run never moves them twice.
if [[ -s "$MOVED" ]]; then
    python3 -I - "$MOVED" <<'PY'
import re
import sys
from pathlib import Path

DOTDOT = re.compile(r"(?<![\w./])((?:\.\./)+)")
PARENTS = re.compile(r"(__file__[^\n]*?\.parents)\[(\d+)\]")

for name in Path(sys.argv[1]).read_text().splitlines():
    path = Path(name)
    try:
        text = path.read_text()
    except UnicodeDecodeError:
        continue
    depth = len(path.parts) - 2  # folders between fednode/ and the file
    # fednode/<depth folders>/file.py: parents[depth] is fednode/, parents[depth + 1] was nexus/, now the repo root
    fixed = PARENTS.sub(lambda m: f"{m.group(1)}[{int(m.group(2)) - 1}]" if int(m.group(2)) > depth else m.group(0), text)
    # `../` that reached the repo root (or above) from the old place needs one fewer
    fixed = DOTDOT.sub(lambda m: m.group(1)[3:] if m.group(1).count("../") >= depth + 2 else m.group(1), fixed)
    if fixed != text:
        path.write_text(fixed)
PY
fi

# --- 5. AGENTS.md repo map: the package gets its own entry ---------------------------------------------------------
if ! grep -q '^- `fednode/` ' AGENTS.md; then
    perl -0pi -e 's{^(- `fednode/cli/` )}{- `fednode/` - the shared package (ADR 0039), installed by nexus-api, Dagster and fncli: the clients, transport and settings. Import name `fednode.*`.\n$1}m' AGENTS.md
fi

# --- report ---------------------------------------------------------------------------------------------------------
if [[ -s "$CONFLICTS" ]]; then
    echo "Left in $SRC (also exists in $DST), merge by hand:" >&2
    cat "$CONFLICTS" >&2
    exit 1
fi
if [[ -d "$SRC" ]]; then
    echo "$SRC is not empty (untracked or ignored files):" >&2
    find "$SRC" -type f >&2
    exit 1
fi
echo "moved $(wc -l < "$MOVED") files to $DST/"
