#!/bin/bash
# Entfernt Sonos-Tool (Dienste, Programm, AirConnect, Logs). Die Konfiguration bleibt,
# außer du antwortest unten mit „alles“.
SRC="$HOME/Library/Application Support/SonosTool/installer-source/uninstall.sh"
if [ ! -f "$SRC" ]; then
  echo "Sonos-Tool ist nicht (mehr) über den Installer installiert."
  read -r -p "Enter zum Schließen …" _; exit 0
fi
TMP="$(mktemp -d)/uninstall.sh"; cp "$SRC" "$TMP"     # Skript liegt im Ordner, der gelöscht wird
read -r -p "Auch die Konfiguration (~/.config/sonos-tool) löschen? [nein/alles] " all
if [ "$all" = "alles" ]; then bash "$TMP" --all; else bash "$TMP"; fi
pkgutil --volume "$HOME" --forget local.sonos-tool >/dev/null 2>&1
read -r -p "Enter zum Schließen …" _
