"""Generate one code-docs page per Python module (mkdocs-gen-files) and the nav for them (SUMMARY.md).

Packages are read through the symlinks in docs/code-src, so the two packages that are both
called `app` (nexus-api and Dagster) get distinct import names: nexus_api and dagster_app.
Tests and migrations are skipped.
"""

from pathlib import Path

import mkdocs_gen_files

CODE_SRC = Path(__file__).resolve().parents[1] / "code-src"
SKIP_PARTS = {"tests", "migrations"}
TITLES = {"fednode": "fednode", "nexus_api": "nexus-api", "dagster_app": "Dagster"}

nav = mkdocs_gen_files.Nav()

for package, title in TITLES.items():
    for path in sorted((CODE_SRC / package).rglob("*.py")):
        relative = path.relative_to(CODE_SRC).with_suffix("")
        if SKIP_PARTS & set(relative.parts) or relative.name.startswith("test_") or relative.name == "__main__":
            continue
        parts = relative.parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
            page = Path("code-docs", *parts, "index.md")
        else:
            page = Path("code-docs", *parts).with_suffix(".md")
        nav_parts = (title, *parts[1:]) if len(parts) > 1 else (title,)
        nav[nav_parts] = page.relative_to("code-docs").as_posix()
        with mkdocs_gen_files.open(page, "w") as fd:
            fd.write(f"::: {'.'.join(parts)}\n")
        mkdocs_gen_files.set_edit_path(page, path)

with mkdocs_gen_files.open("code-docs/SUMMARY.md", "w") as fd:
    fd.write("* [Overview](index.md)\n")
    fd.writelines(f"* {line}" if False else line for line in nav.build_literate_nav())
