"""Install the demo's tools into .local/demo (gitignored): a venv with Playwright, python-pptx and what the screenshots
and the deck need, and Chromium. Safe to rerun.

Usage: python scripts/demo/setup.py
"""
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / ".local" / "demo"
VENV = HOME / "venv"


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def install_python_tools():
    if not VENV.exists():
        run("python3", "-m", "venv", VENV)
    run(VENV / "bin" / "pip", "install", "-q", "playwright", "requests", "python-pptx", "pillow", "pyyaml")
    run(VENV / "bin" / "playwright", "install", "chromium")


def main():
    install_python_tools()
    print(f"demo tools ready in {HOME}")


if __name__ == "__main__":
    main()
