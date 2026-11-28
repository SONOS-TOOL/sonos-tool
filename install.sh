#!/usr/bin/env bash
# Installiert sonos-tool: Python-Umgebung, Befehl `sonos`, AirPlay-Brücke, Web-Oberfläche.
# Läuft auf macOS und Linux (Raspberry Pi). Erneut ausführen = aktualisieren.
#
#   ./install.sh                 alles installieren und starten
#   ./install.sh --no-bridge     ohne AirPlay-Brücke
#   ./install.sh --no-web        ohne Web-Oberfläche
#   ./install.sh --no-menubar    ohne Symbol in der Menüleiste (nur Mac)
#   ./install.sh --no-start      installieren, aber nichts starten/Autostart einrichten
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WITH_BRIDGE=1
WITH_WEB=1
WITH_MENUBAR=1
START=1
for arg in "$@"; do
  case "$arg" in
    --no-bridge) WITH_BRIDGE=0 ;;
    --no-web) WITH_WEB=0 ;;
    --no-menubar) WITH_MENUBAR=0 ;;
    --no-start) START=0 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $arg (siehe --help)"; exit 2 ;;
  esac
done

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mFehler:\033[0m %s\n' "$*" >&2; exit 1; }

OS="$(uname -s)"
if [ "$OS" = "Darwin" ]; then
  APP_DIR="$HOME/Library/Application Support/SonosTool"
else
  APP_DIR="$HOME/.local/share/sonos-tool"
fi
CONF_DIR="$HOME/.config/sonos-tool"
BIN_DIR="$HOME/.local/bin"
VENV="$APP_DIR/venv"

bold "1/5  Python suchen"
PY=""
# Wichtig auf macOS: /usr/bin/python3 NICHT verwenden – das ist nur ein Platzhalter,
# der die Installation der Xcode-Entwicklerwerkzeuge auslöst.
CANDIDATES=(/usr/local/bin/python3 /opt/homebrew/bin/python3)
[ "$OS" != "Darwin" ] && CANDIDATES+=(/usr/bin/python3)
CANDIDATES+=("$(command -v python3 2>/dev/null || true)")
for c in "${CANDIDATES[@]}"; do
  [ -n "$c" ] && [ -x "$c" ] || continue
  [ "$OS" = "Darwin" ] && [ "$c" = "/usr/bin/python3" ] && continue
  if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  if [ "$OS" = "Darwin" ]; then
    die "Python 3.11 oder neuer fehlt. Installiere es von https://www.python.org/downloads/macos/ und starte install.sh erneut."
  else
    die "Python 3.11 oder neuer fehlt. Auf dem Raspberry Pi: sudo apt install python3 python3-venv"
  fi
fi
ok "$("$PY" --version) ($PY)"

bold "2/5  Programm installieren"
mkdir -p "$APP_DIR" "$CONF_DIR" "$BIN_DIR"
if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c 'import sys' 2>/dev/null; then
  rm -rf "$VENV"
  "$PY" -m venv "$VENV" || die "Python-Umgebung konnte nicht angelegt werden. (Linux: sudo apt install python3-venv)"
fi
PIP=("$VENV/bin/python" -m pip install --quiet --disable-pip-version-check)
"${PIP[@]}" --upgrade "$SRC" \
  || die "Installation der Python-Pakete fehlgeschlagen (Internetverbindung?)."
# eigenes Paket immer frisch einspielen, auch wenn die Versionsnummer gleich blieb
"${PIP[@]}" --force-reinstall --no-deps "$SRC" >/dev/null \
  || die "Installation von sonos-tool fehlgeschlagen."
# Bau-Reste von pip im Projektordner aufräumen
rm -rf "$SRC/build" "$SRC/src/sonos_tool.egg-info"
ln -sf "$VENV/bin/sonos" "$BIN_DIR/sonos"
ok "Befehl installiert: $BIN_DIR/sonos"

if [ ! -f "$CONF_DIR/config.toml" ]; then
  cp "$SRC/config.example.toml" "$CONF_DIR/config.toml"
  ok "Konfiguration angelegt: $CONF_DIR/config.toml"
else
  ok "Vorhandene Konfiguration bleibt: $CONF_DIR/config.toml"
fi

# ~/.local/bin in den PATH aufnehmen, falls nötig
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    RC="$HOME/.zshrc"; [ "$OS" != "Darwin" ] && RC="$HOME/.bashrc"
    if ! grep -qs 'sonos-tool: PATH' "$RC"; then
      printf '\n# sonos-tool: PATH\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$RC"
      warn "PATH ergänzt in $RC – neues Terminal-Fenster öffnen, damit 'sonos' gefunden wird."
    fi
    ;;
esac

SONOS="$VENV/bin/sonos"

bold "3/5  AirPlay-Brücke (AirConnect)"
if [ "$WITH_BRIDGE" = 1 ]; then
  "$SONOS" bridge install || die "AirConnect konnte nicht installiert werden (siehe Meldung oben)."
else
  warn "übersprungen (--no-bridge)"
fi

bold "4/5  Dienste starten"
if [ "$START" = 1 ]; then
  if [ "$WITH_BRIDGE" = 1 ]; then "$SONOS" bridge start; fi
  # Web-Oberfläche und Menü-Symbol neu starten, damit sie sicher den neuen Programmstand
  # laufen lassen (sonst kennt ein alter Prozess z. B. neue Einstellungen nicht).
  # Die Brücke nur bei geänderter Startkonfiguration – ein Neustart unterbricht die Musik.
  if [ "$WITH_WEB" = 1 ]; then "$SONOS" web restart; fi
  if [ "$OS" = "Darwin" ] && [ "$WITH_MENUBAR" = 1 ]; then "$SONOS" menubar restart; fi
  if [ "$OS" = "Linux" ] && command -v loginctl >/dev/null; then
    if [ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null)" != "yes" ]; then
      warn "Damit die Dienste ohne Anmeldung beim Booten starten, einmalig ausführen:"
      warn "  sudo loginctl enable-linger $USER"
    fi
  fi
else
  warn "übersprungen (--no-start)"
fi

bold "5/5  Fertig"
cat <<EOF

  Ausprobieren:    sonos status
  Hilfe:           sonos --help
  Alles prüfen:    sonos doctor
EOF
if [ "$OS" = "Darwin" ]; then
  cat <<'EOF'

  WICHTIG (macOS): Beim ersten Start fragt macOS, ob „airupnp“ und „Python“
  Geräte im lokalen Netzwerk finden dürfen → jeweils „Erlauben“ klicken.
  Verpasst? Systemeinstellungen → Datenschutz & Sicherheit → Lokales Netzwerk.
EOF
fi
