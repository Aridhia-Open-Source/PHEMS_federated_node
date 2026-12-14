"""Install the demo recorder's tools into .local/demo (gitignored): a venv with Playwright and a static ffmpeg,
Chromium, and the VHS and ttyd binaries. Safe to rerun.

Usage: python scripts/demo/setup.py
"""
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / ".local" / "demo"
BIN = HOME / "bin"
VENV = HOME / "venv"
VHS_VERSION = "2.0.0"
TTYD_VERSION = "1.7.7"
VHS_URL = f"https://github.com/charmbracelet/vhs/releases/download/v{VHS_VERSION}/vhs_{VHS_VERSION}_Linux_x86_64.tar.gz"
TTYD_URL = f"https://github.com/tsl0922/ttyd/releases/download/{TTYD_VERSION}/ttyd.x86_64"


def run(*cmd):
    subprocess.run([str(c) for c in cmd], check=True)


def download(url: str, target: Path):
    with urllib.request.urlopen(url) as response, open(target, "wb") as out:
        shutil.copyfileobj(response, out)


def install_python_tools():
    if not VENV.exists():
        run("python3", "-m", "venv", VENV)
    run(VENV / "bin" / "pip", "install", "-q", "playwright", "imageio-ffmpeg", "requests", "python-pptx", "pillow", "pyyaml")
    run(VENV / "bin" / "playwright", "install", "chromium")
    ffmpeg = subprocess.run(
        [VENV / "bin" / "python", "-c", "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    link = BIN / "ffmpeg"
    link.unlink(missing_ok=True)
    link.symlink_to(ffmpeg)


def install_binaries():
    archive = HOME / "vhs.tar.gz"
    download(VHS_URL, archive)
    with tarfile.open(archive) as tar:
        member = next(m for m in tar.getmembers() if m.isfile() and Path(m.name).name == "vhs")
        member.name = "vhs"
        tar.extract(member, BIN)
    archive.unlink()
    download(TTYD_URL, BIN / "ttyd")
    for name in ("vhs", "ttyd"):
        (BIN / name).chmod(0o755)


def main():
    BIN.mkdir(parents=True, exist_ok=True)
    install_python_tools()
    install_binaries()
    print(f"demo tools ready in {HOME}")


if __name__ == "__main__":
    main()
