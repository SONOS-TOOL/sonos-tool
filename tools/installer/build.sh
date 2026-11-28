#!/bin/bash
# Baut den macOS-Installer: dist/Sonos-Tool-<Version>.pkg und dist/Sonos-Tool-<Version>.dmg
# (das Image enthält Installer, Deinstaller und README). Nur Bordmittel: pkgbuild, productbuild, hdiutil.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml")"
STAGE="$ROOT/build/installer"
DIST="$ROOT/dist"
rm -rf "$STAGE"; mkdir -p "$STAGE" "$DIST"

# 1) Nutzdaten: Quellen landen in ~/Library/Application Support/SonosTool/installer-source
PAYLOAD="$STAGE/root/Library/Application Support/SonosTool/installer-source"
mkdir -p "$PAYLOAD"
rsync -a --exclude '__pycache__' --exclude '*.egg-info' --exclude '.DS_Store' \
  "$ROOT/src" "$ROOT/pyproject.toml" "$ROOT/config.example.toml" \
  "$ROOT/install.sh" "$ROOT/uninstall.sh" "$ROOT/README.md" "$ROOT/LICENSE" "$ROOT/docs" "$PAYLOAD/"

# 2) Komponenten-Paket mit postinstall (richtet alles per install.sh ein)
pkgbuild --quiet --root "$STAGE/root" --install-location "/" --scripts "$HERE/scripts" \
  --identifier local.sonos-tool --version "$VERSION" --ownership preserve \
  "$STAGE/sonos-tool-core.pkg"

# 3) Installer mit Begrüßung, Python-Prüfung und Abschlussseite
sed "s/__VERSION__/$VERSION/" "$HERE/distribution.xml" > "$STAGE/distribution.xml"
PKG="$DIST/Sonos-Tool-$VERSION.pkg"
productbuild --quiet --distribution "$STAGE/distribution.xml" --resources "$HERE/resources" \
  --package-path "$STAGE" "$PKG"

# 4) Image zum Weitergeben
IMG="$STAGE/image"; mkdir -p "$IMG"
cp "$PKG" "$IMG/Sonos-Tool installieren.pkg"
cp "$HERE/Sonos-Tool deinstallieren.command" "$IMG/"
cp "$ROOT/README.md" "$IMG/Anleitung (README).md"
DMG="$DIST/Sonos-Tool-$VERSION.dmg"; rm -f "$DMG"
hdiutil create -quiet -volname "Sonos-Tool $VERSION" -srcfolder "$IMG" -format UDZO -ov "$DMG"

# 5) Download-Seite: Mac-Datei ablegen, Linux-Paket, iPhone-Vorschau und Versionsangaben erneuern
SITE="$ROOT/site"
if [ -f "$SITE/index.html" ]; then
  cp "$DMG" "$SITE/Sonos-Tool.dmg"
  PY=""
  for p in /usr/local/bin/python3 /opt/homebrew/bin/python3; do [ -x "$p" ] && PY="$p" && break; done
  if [ -n "$PY" ]; then "$PY" "$ROOT/tools/site/build.py"; else echo "Hinweis: Python fehlt – Webseite nicht aktualisiert"; fi
fi

echo "Fertig:"
echo "  $PKG"
echo "  $DMG"
[ -f "$SITE/Sonos-Tool.dmg" ] && echo "  $SITE (Download-Seite, zum Hochladen)"
