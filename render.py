#!/usr/bin/env python3
"""Render an Instagram post HTML file (1080x1350) to PNG with headless Chrome.

Usage: python3 render.py posts/2026-12-07-odoo-inventory.html
Writes the PNG next to the HTML file and prints its public raw GitHub URL.
"""
import pathlib
import shutil
import subprocess
import sys

W, H = 1080, 1350
REPO_RAW = "https://raw.githubusercontent.com/kriyonsoftworks/kriyonsoftworks/instagram-assets"


def chrome():
    for name in ("google-chrome", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return path
    sys.exit("No Chrome/Chromium found")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    html = pathlib.Path(sys.argv[1]).resolve()
    png = html.with_suffix(".png")
    subprocess.run(
        [
            chrome(), "--headless=new", "--disable-gpu", "--no-sandbox",
            "--hide-scrollbars", "--force-device-scale-factor=1",
            "--virtual-time-budget=4000",
            f"--window-size={W},{H}", f"--screenshot={png}", html.as_uri(),
        ],
        check=True, capture_output=True,
    )
    repo_root = pathlib.Path(__file__).resolve().parent
    print(png)
    print(f"{REPO_RAW}/{png.relative_to(repo_root).as_posix()}")


if __name__ == "__main__":
    main()
