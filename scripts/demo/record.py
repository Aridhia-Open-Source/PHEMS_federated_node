"""Record demo chapters on the live cluster.

Usage (from the repo root, via `mise run demo-record`):
    python -m scripts.demo.record --list
    python -m scripts.demo.record --all             # the four steps (infrastructure, site, project, run) then the UI tour, each stitched when done
    python -m scripts.demo.record run               # record one chapter, then stitch it
    python -m scripts.demo.record run --stitch-only
"""
import argparse
import importlib
import pkgutil

from scripts.demo import chapters, config, stitch
from scripts.demo.capture import browser
from scripts.demo.steps import run_chapter


def load_chapters() -> dict:
    found = {}
    for info in pkgutil.iter_modules(chapters.__path__):
        module = importlib.import_module(f"scripts.demo.chapters.{info.name}")
        found[module.NAME] = module
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("chapter", nargs="*", help="chapter names to record")
    parser.add_argument("--all", action="store_true", help="every chapter in order; the first one resets the site and the node")
    parser.add_argument("--list", action="store_true", help="list the chapters")
    parser.add_argument("--from", dest="first", default="", help="start the (first) chapter at this step id, keeping the earlier clips")
    parser.add_argument("--stitch-only", action="store_true", help="re-stitch the clips of the last recording")
    parser.add_argument("--login", action="store_true", help="sign in to the UIs again (done automatically if missing)")
    args = parser.parse_args()
    available = load_chapters()
    if args.list:
        for module in sorted(available.values(), key=lambda m: m.NUMBER):
            print(f"{module.NAME:20} {module.NUMBER:02} {module.TITLE}")
        return
    names = [m.NAME for m in sorted(available.values(), key=lambda m: m.NUMBER)] if args.all else args.chapter
    # a chapter with LOGIN = False starts before the node is up and signs in itself, off camera, as a step; the sign-in
    # is only needed first if the run starts with a chapter that has none
    needs_login = bool(names) and getattr(available[names[0]], "LOGIN", True)
    if not args.stitch_only and needs_login and (args.login or not config.STORAGE_STATE.exists()):
        browser.login()
    for index, name in enumerate(names):
        module = available[name]
        if not args.stitch_only:
            run_chapter(name, module.STEPS, args.first if index == 0 else "")
        out = stitch.stitch(name, f"{module.NUMBER:02}-{name}")
        print(f"[{name}] {out}")


if __name__ == "__main__":
    main()
