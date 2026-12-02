"""Download the official llama.cpp CPU engine (no GPU build) for this computer into app/llama-new/.

Potatotop scores models with this engine. It's fetched from llama.cpp's own GitHub releases, not bundled.
Pinned to a tested build by default so everyone's scores are comparable; pass --latest for the newest.

Usage:  python get_engine.py [--latest]
"""
import os

os.environ.pop("SSLKEYLOGFILE", None)  # some antivirus web-shields set this to a pipe, which crashes Python HTTPS

import io
import json
import platform
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEST = HERE / "llama-new"
TESTED_BUILD = "b12927"   # the build Potatotop's published scores were checked with (2 Dec 2026)
UA = {"User-Agent": "potatotop/0.1 (+https://github.com/twaai/potatotop)"}


def wanted_asset():
    os_, arch = platform.system(), platform.machine().lower()
    arm = arch in ("arm64", "aarch64")
    if os_ == "Windows":
        return f"bin-win-cpu-{'arm64' if arm else 'x64'}.zip"
    if os_ == "Darwin":
        return f"bin-macos-{'arm64' if arm else 'x64'}.tar.gz"
    if os_ == "Linux":
        return f"bin-ubuntu-{'arm64' if arm else 'x64'}.tar.gz"
    sys.exit(f"Sorry, no ready-made llama.cpp download for {os_}/{arch}. Build llama.cpp yourself and put it in {DEST}.")


def main():
    tag = "latest" if "--latest" in sys.argv else f"tags/{TESTED_BUILD}"
    url = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/{tag}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        rel = json.load(r)
    suffix = wanted_asset()
    asset = next((a for a in rel["assets"] if a["name"].endswith(suffix)), None)
    if not asset:
        sys.exit(f"No '{suffix}' file in llama.cpp release {rel.get('tag_name')}.")
    print(f"Downloading {asset['name']} ({asset['size'] / 1e6:.0f} MB) from llama.cpp's GitHub releases...")
    with urllib.request.urlopen(urllib.request.Request(asset["browser_download_url"], headers=UA), timeout=300) as r:
        blob = r.read()
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir()
    if asset["name"].endswith(".zip"):
        zipfile.ZipFile(io.BytesIO(blob)).extractall(DEST)
    else:
        with tarfile.open(fileobj=io.BytesIO(blob)) as t:
            t.extractall(DEST, filter="data")
    # some archives put everything in a sub-folder: flatten so the engine files sit directly in llama-new/
    inner = [p for p in DEST.iterdir() if p.is_dir()]
    if len(inner) == 1 and not any(DEST.glob("*llama*")):
        for p in inner[0].iterdir():
            shutil.move(str(p), DEST / p.name)
        inner[0].rmdir()
    (DEST / "BUILD.txt").write_text(rel.get("tag_name", "?") + "\n")
    print(f"Engine {rel.get('tag_name')} ready in {DEST}")


if __name__ == "__main__":
    main()
