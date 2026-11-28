"""Brücke auf einem anderen Gerät steuern (z. B. Raspberry Pi).

Ist in der Konfiguration ``[bridge] remote = "sonospi.local"`` gesetzt, läuft die
AirPlay-Brücke dort. Der Mac fragt dann über die Web-Oberfläche des Pi nach, ob die
Brücke läuft, und schaltet sie dort ein und aus (GET/POST ``/api/bridge``).

Jede Anfrage trägt den Header ``X-Sonos-Tool-Remote``. Ein Gerät, das selbst auf ein
anderes verweist, leitet so eine Anfrage nicht noch einmal weiter – das verhindert
Schleifen, falls zwei Geräte aufeinander zeigen.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from .errors import ToolError

DEFAULT_PORT = 8080
TIMEOUT = 4            # Sekunden; die Menüleiste fragt im Hintergrund
HEADER = "X-Sonos-Tool-Remote"


def base_url(remote: str) -> str:
    host = remote.strip()
    if ":" not in host:
        host = f"{host}:{DEFAULT_PORT}"
    return f"http://{host}"


def _request(remote: str, method: str, path: str, body: dict | None = None, timeout: float = TIMEOUT) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base_url(remote) + path, data=data, method=method, headers={
        "X-Sonos-Tool": "1", HEADER: "1", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            reply = json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as exc:
        with exc:
            try:
                reply = json.loads(exc.read() or b"{}")
            except ValueError:
                reply = {}
        raise ToolError(f"{remote}: {reply.get('error') or f'Fehler {exc.code}'}", reply.get("hint", "")) from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ToolError(
            f"Die Brücke auf {remote} ist nicht erreichbar.",
            "Läuft das Gerät und ist es im selben WLAN? Dort prüfen: sonos web status",
        ) from exc
    if not reply.get("ok", False):
        raise ToolError(f"{remote}: {reply.get('error', 'unbekannter Fehler')}", reply.get("hint", ""))
    return reply


def bridge_on(remote: str, timeout: float = TIMEOUT) -> bool:
    """Läuft die Brücke dort? Wirft ToolError, wenn das Gerät nicht antwortet."""
    state = _request(remote, "GET", "/api/bridge", timeout=timeout).get("bridge")
    if not isinstance(state, bool):
        raise ToolError(f"{remote} meldet keinen Zustand der Brücke.",
                        "Ist dort eine aktuelle Version installiert? (Installer erneut ausführen)")
    return state


def set_bridge(remote: str, on: bool) -> bool:
    """Brücke dort ein- oder ausschalten. Gibt den neuen Zustand zurück."""
    reply = _request(remote, "POST", "/api/bridge", {"on": bool(on)}, timeout=30)   # Start dauert ein paar Sekunden
    return bool(reply.get("bridge", on))
