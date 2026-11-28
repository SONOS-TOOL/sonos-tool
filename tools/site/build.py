#!/usr/bin/env python3
"""Download-Seite (site/) auf den aktuellen Stand bringen.

  python3 tools/site/build.py

* site/demo/iphone.html  – die ECHTE iPhone-Oberfläche (src/sonos_tool/static/index.html),
                           mit vorgeschaltetem Beispiel-Lautsprecher (demo/store.js, demo/mock.js)
* site/img/              – Menüleisten-Symbole aus dem Programm
* site/sonos-tool-linux.tar.gz – Programm für Raspberry Pi und Linux-Server
* site/index.html        – Version und Dateigrößen im Block window.SITE

Die Mac-Datei (site/Sonos-Tool.dmg) legt tools/installer/build.sh dorthin.
"""

from __future__ import annotations

import io
import re
import shutil
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
STATIC = ROOT / "src" / "sonos_tool" / "static"
LINUX_FILES = ["src", "pyproject.toml", "config.example.toml", "install.sh", "uninstall.sh", "README.md", "LICENSE", "docs"]
SKIP = {"__pycache__", ".DS_Store"}
FIXED_MTIME = 1_700_000_000          # gleiche Eingabe → gleiche Datei


def build_iphone_demo() -> None:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    # Manifest und Symbole zeigen auf Pfade des echten Servers – auf der Webseite weglassen
    html = re.sub(r'\s*<link rel="(manifest|apple-touch-icon|icon)"[^>]*>', "", html)
    inject = '<meta charset="utf-8">\n<script src="store.js"></script>\n<script src="mock.js"></script>'
    if '<meta charset="utf-8">' not in html:
        raise SystemExit("static/index.html: <meta charset> nicht gefunden – Demo nicht erzeugt")
    html = html.replace('<meta charset="utf-8">', inject, 1)
    html = html.replace("<title>Sonos</title>", "<title>Sonos-Tool · iPhone-Vorschau</title>", 1)
    # Im iPhone-Rahmen sitzt die Seite fest wie eine App: kein Scrollen, kein Gummiband-Effekt
    # Statusleiste des iPhones simulieren: im Rahmen gibt es kein env(safe-area-inset-top)
    html = html.replace("</head>", "<style>html, body { overflow: hidden !important; overscroll-behavior: none; }\n"
                        "main { padding-top: 72px !important; }</style>\n</head>", 1)
    (SITE / "demo").mkdir(parents=True, exist_ok=True)
    (SITE / "demo" / "iphone.html").write_text(html, encoding="utf-8")


def copy_icons() -> None:
    (SITE / "img").mkdir(exist_ok=True)
    for name in ("menubar-on.png", "menubar-off.png", "icon-192.png"):
        shutil.copyfile(STATIC / name, SITE / "img" / name)


def _filter(info: tarfile.TarInfo) -> tarfile.TarInfo | None:
    parts = Path(info.name).parts
    if any(p in SKIP or p.endswith(".egg-info") for p in parts):
        return None
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    info.mtime = FIXED_MTIME
    executable = info.isdir() or info.name.endswith(".sh")
    info.mode = 0o755 if executable else 0o644
    return info


def build_linux_tarball() -> Path:
    out = SITE / "sonos-tool-linux.tar.gz"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9) as tar:
        for name in LINUX_FILES:
            tar.add(ROOT / name, arcname=f"sonos-tool/{name}", filter=_filter, recursive=True)
    out.write_bytes(buf.getvalue())
    return out


def kb(path: Path) -> str:
    return f"{(path.stat().st_size + 1023) // 1024} KB" if path.exists() else "–"


def update_index(version: str, tarball: Path) -> None:
    index = SITE / "index.html"
    html = index.read_text(encoding="utf-8")
    for key, value in (("version", version), ("macSize", kb(SITE / "Sonos-Tool.dmg")), ("linuxSize", kb(tarball))):
        html, n = re.subn(rf'^(  {key}: )"[^"]*"', rf'\g<1>"{value}"', html, count=1, flags=re.M)
        if n != 1:
            raise SystemExit(f"site/index.html: Feld {key} im Block window.SITE fehlt")
    index.write_text(html, encoding="utf-8")


def main() -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    build_iphone_demo()
    copy_icons()
    tarball = build_linux_tarball()
    update_index(version, tarball)
    print(f"Webseite aktualisiert (Version {version}): {SITE}")


if __name__ == "__main__":
    main()
