#!/usr/bin/env bash
# Entfernt sonos-tool wieder vollständig.
#   ./uninstall.sh          Dienste, Programm, AirConnect und Logs entfernen (Konfiguration bleibt)
#   ./uninstall.sh --all    zusätzlich die Konfiguration löschen
set -uo pipefail

ALL=0
[ "${1:-}" = "--all" ] && ALL=1

OS="$(uname -s)"
if [ "$OS" = "Darwin" ]; then
  APP_DIR="$HOME/Library/Application Support/SonosTool"
  LOG_DIR="$HOME/Library/Logs/SonosTool"
else
  APP_DIR="$HOME/.local/share/sonos-tool"
  LOG_DIR="$APP_DIR/logs"
fi
CONF_DIR="$HOME/.config/sonos-tool"
SONOS="$APP_DIR/venv/bin/sonos"

echo "Folgendes wird entfernt:"
echo "  - Autostart und laufende Dienste (AirPlay-Brücke, Web-Oberfläche, Menüleisten-Symbol)"
echo "  - $APP_DIR  (Programm, AirConnect)"
echo "  - $LOG_DIR"
echo "  - $HOME/.local/bin/sonos"
[ "$ALL" = 1 ] && echo "  - $CONF_DIR  (Konfiguration)"
read -r -p "Fortfahren? [j/N] " answer
case "$answer" in j|J|ja|Ja|y|Y) ;; *) echo "Abgebrochen."; exit 0 ;; esac

if [ -x "$SONOS" ]; then
  "$SONOS" bridge disable 2>/dev/null
  "$SONOS" web disable 2>/dev/null
  [ "$OS" = "Darwin" ] && "$SONOS" menubar disable 2>/dev/null
else
  # Fallback, falls das Programm schon fehlt
  if [ "$OS" = "Darwin" ]; then
    for label in local.sonos-tool.bridge local.sonos-tool.web local.sonos-tool.menubar; do
      launchctl bootout "gui/$(id -u)/$label" 2>/dev/null
      rm -f "$HOME/Library/LaunchAgents/$label.plist"
    done
  else
    for label in local.sonos-tool.bridge local.sonos-tool.web; do
      systemctl --user disable --now "$label.service" 2>/dev/null
      rm -f "$HOME/.config/systemd/user/$label.service"
    done
    systemctl --user daemon-reload 2>/dev/null
  fi
fi

rm -rf "$APP_DIR" "$LOG_DIR"
rm -f "$HOME/.local/bin/sonos"
[ "$ALL" = 1 ] && rm -rf "$CONF_DIR"
echo "sonos-tool wurde entfernt."
[ "$ALL" = 0 ] && echo "Die Konfiguration liegt weiterhin in $CONF_DIR (löschen mit --all)."
echo "Hinweis: Die Zeile '# sonos-tool: PATH' in ~/.zshrc bzw. ~/.bashrc kannst du von Hand entfernen."
