"""Kleine Web-Oberfläche fürs iPhone (nur lokales Netz).

Schutzmaßnahmen:
  * Nur Anfragen von privaten Adressen (192.168.x, 10.x, 172.16–31.x,
    169.254.x, 127.x) werden beantwortet, alle anderen bekommen 403.
  * Nur IPv4 – keine öffentlich routbaren IPv6-Adressen.
  * Host-Header muss eine IP, localhost oder *.local sein (gegen DNS-Rebinding).
  * Steuerbefehle (POST) brauchen den Header X-Sonos-Tool (gegen CSRF von
    fremden Webseiten).
  * Gegen Lahmlegen (Slowloris): Verbindungen ohne vollständige Anfrage werden
    nach REQUEST_TIMEOUT Sekunden geschlossen, mehr als MAX_CONNECTIONS
    gleichzeitige Verbindungen sofort abgewiesen.
Aus dem Internet ist der Server ohnehin nur erreichbar, wenn man im Router
eine Portweiterleitung einrichtet – das sollte man nicht tun.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Callable

from . import __version__
from .config import Config
from .errors import SpeakerUnreachable, ToolError
from .speaker import EQ_PRESETS, Speaker, SpeakerCache, primary_ip

REQUEST_TIMEOUT = 15     # Sekunden ohne Daten → Verbindung schließen
MAX_CONNECTIONS = 64     # gleichzeitig offene Verbindungen (iPhone + TV brauchen eine Handvoll)

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/tv": ("tv.html", "text/html; charset=utf-8"),         # Fernseher / Fire TV
    "/tv/": ("tv.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/apple-touch-icon.png": ("apple-touch-icon.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/favicon.ico": ("icon-192.png", "image/png"),
}


def is_local_client(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if isinstance(addr, ipaddress.IPv6Address):
        return addr.is_loopback or addr.is_link_local
    return addr.is_private and not addr.is_multicast and not addr.is_unspecified


def is_allowed_host(host_header: str) -> bool:
    """Erlaubt: IP-Adressen, localhost, Bonjour-Namen (*.local), eigener Rechnername."""
    if not host_header:
        return True  # HTTP/1.0 ohne Host – kommt im LAN praktisch nicht vor
    host = host_header.strip().lower()
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    own = socket.gethostname().lower()
    if host in ("localhost", own, own.split(".", 1)[0]):
        return True
    # Namen, die nur im Heimnetz aufgelöst werden (Bonjour, FRITZ!Box, Router)
    return host.endswith(LAN_SUFFIXES)


LAN_SUFFIXES = (".local", ".fritz.box", ".home.arpa", ".lan", ".home", ".internal", ".localdomain")


def bonjour_name() -> str | None:
    """Name, unter dem der Rechner per Bonjour erreichbar ist (z. B. MacBook-Pro.local)."""
    import subprocess
    if sys.platform == "darwin":
        r = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True, text=True)
        name = r.stdout.strip()
    else:
        name = socket.gethostname().split(".", 1)[0]
    return f"{name}.local" if name else None


def _static(name: str) -> bytes:
    return resources.files("sonos_tool").joinpath("static", name).read_bytes()


class System:
    """AirPlay-Brücke – eigene Klasse, damit Tests ohne echte Dienste laufen.

    Läuft die Brücke auf einem anderen Gerät ([bridge] remote), wird dorthin weitergeleitet,
    aber nie ein zweites Mal (forwarded): so entstehen keine Schleifen zwischen Geräten."""

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def bridge_on(self, forwarded: bool = False) -> bool | None:
        from . import power
        if forwarded and self.cfg.bridge.remote:
            return None
        return power.bridge_running(self.cfg)

    def set_bridge(self, on: bool, forwarded: bool = False) -> None:
        """Nur die Brücke schalten. (Das Ein/Aus im Mac-Fenster stoppt auch die
        Web-Oberfläche – vom iPhone aus würde man sich damit selbst aussperren.)"""
        from . import power
        if forwarded and self.cfg.bridge.remote:
            raise ToolError("Dieses Gerät leitet selbst an ein anderes weiter.",
                            "In den Einstellungen des Macs [bridge] remote auf das Gerät setzen, "
                            "auf dem die Brücke wirklich läuft.")
        power.set_bridge(self.cfg, on)


class App:
    """Logik der API, unabhängig vom HTTP-Server (gut testbar)."""

    def __init__(self, cfg: Config, cache: SpeakerCache | None = None, system: System | None = None):
        self.cfg = cfg
        self.cache = cache or SpeakerCache(cfg)
        self.system = system or System(cfg)

    def _status(self, sp: Speaker) -> dict:
        st = sp.status().to_dict()
        # Lokales Cover (AirPlay vom Mac) über eigene Adresse ausliefern, Pfad nicht preisgeben
        if st.pop("cover_path", ""):
            st["album_art"] = f"/api/cover?k={st.get('cover_key', '')}"
        try:
            eq = sp.eq()
        except ToolError:
            eq = None
        return {"ok": True, "status": st, "eq": eq,
                "volume_max": self.cfg.volume.max, "step": self.cfg.volume.step}

    def _full_status(self, forwarded: bool = False) -> dict:
        data = self.cache.run(self._status)
        data["bridge"] = self.system.bridge_on(forwarded=forwarded)
        return data

    def bridge_state(self, forwarded: bool = False) -> tuple[int, dict]:
        """Nur der Zustand der Brücke – funktioniert auch, wenn der Lautsprecher nicht antwortet."""
        return 200, {"ok": True, "bridge": self.system.bridge_on(forwarded=forwarded)}

    def handle(self, action: str, body: dict, forwarded: bool = False) -> tuple[int, dict]:
        actions: dict[str, Callable[[Speaker], object]] = {
            "play": lambda s: s.play(),
            "pause": lambda s: s.pause(),
            "toggle": lambda s: s.toggle(),
            "next": lambda s: s.next(),
            "prev": lambda s: s.previous(),
            "mute": lambda s: s.toggle_mute(),
        }
        try:
            if action == "status":
                return 200, self._full_status(forwarded)
            if action == "volume":
                if "value" in body:
                    value = _int(body["value"])
                    self.cache.run(lambda s: s.set_volume(value))
                elif "delta" in body:
                    delta = _int(body["delta"])
                    self.cache.run(lambda s: s.change_volume(delta))
                else:
                    return 400, {"ok": False, "error": "Lautstärke fehlt."}
            elif action == "eq":
                values = {}
                for key in ("bass", "treble"):
                    if key in body:
                        values[key] = _int(body[key])
                if "loudness" in body:
                    if not isinstance(body["loudness"], bool):
                        raise ValueError
                    values["loudness"] = body["loudness"]
                if not values:
                    return 400, {"ok": False, "error": "Bass, Höhen oder Loudness fehlt."}
                self.cache.run(lambda s: s.set_eq(**values))
            elif action == "preset":
                key = body.get("key")
                if key not in EQ_PRESETS:
                    return 400, {"ok": False, "error": "Unbekanntes Preset."}
                self.cache.run(lambda s: s.apply_preset(key))
            elif action == "bridge":
                if not isinstance(body.get("on"), bool):
                    raise ValueError
                self.system.set_bridge(body["on"], forwarded=forwarded)
                try:
                    return 200, self._full_status(forwarded)
                except ToolError:                    # Brücke geschaltet, nur der Lautsprecher fehlt
                    return 200, {"ok": True, "bridge": self.system.bridge_on(forwarded=forwarded)}
            elif action in actions:
                self.cache.run(actions[action])
            else:
                return 404, {"ok": False, "error": f"Unbekannter Befehl: {action}"}
            return 200, self._full_status(forwarded)
        except ValueError:
            return 400, {"ok": False, "error": "Ungültiger Wert."}
        except SpeakerUnreachable as exc:
            return 503, {"ok": False, "error": exc.message, "hint": exc.hint}
        except ToolError as exc:
            code = 503 if "gefunden" in exc.message else 409
            return code, {"ok": False, "error": exc.message, "hint": exc.hint}


def _int(value) -> int:
    if isinstance(value, bool):
        raise ValueError
    return int(value)


def make_handler(app: App, log: Callable[[str], None]):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"sonos-tool/{__version__}"
        protocol_version = "HTTP/1.1"
        timeout = REQUEST_TIMEOUT

        def log_message(self, fmt, *args):
            log(f"{self.client_address[0]} {fmt % args}")

        # --- Sicherheit ----------------------------------------------------
        def _guard(self) -> bool:
            if not is_local_client(self.client_address[0]):
                self._json(403, {"ok": False, "error": "Nur aus dem lokalen Netz erreichbar."})
                return False
            if not is_allowed_host(self.headers.get("Host", "")):
                self._json(403, {"ok": False, "error": "Unerlaubter Host-Name."})
                return False
            return True

        # --- Antworten -----------------------------------------------------
        def _send(self, code: int, data: bytes, ctype: str, cache: str = "no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype.startswith("text/html"):
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; img-src 'self' http: data:; "
                    "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                    "connect-src 'self'; frame-ancestors 'none'",
                )
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _forwarded(self) -> bool:
            from .remote import HEADER
            return self.headers.get(HEADER) == "1"

        def _json(self, code: int, obj: dict):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _send_cover(self):
            """Aktuelles Mac-Cover (nur Dateien aus dem Cover-Ordner)."""
            from .mac_nowplaying import cover_dir, now_playing
            info = now_playing() or {}
            path = info.get("cover_path") or ""
            base = cover_dir().resolve()
            try:
                p = Path(path).resolve()
                ok = path and p.is_file() and p.parent == base
            except OSError:
                ok = False
            if not ok:
                self._json(404, {"ok": False, "error": "Kein Cover."})
                return
            data = p.read_bytes()
            ctype = "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
            self._send(200, data, ctype, cache="max-age=3600")

        # --- Methoden ------------------------------------------------------
        def do_GET(self):
            if not self._guard():
                return
            path = self.path.split("?", 1)[0]
            if path == "/api/health":
                self._json(200, {"ok": True, "version": __version__})
            elif path == "/api/status":
                self._json(*app.handle("status", {}, forwarded=self._forwarded()))
            elif path == "/api/bridge":
                self._json(*app.bridge_state(forwarded=self._forwarded()))
            elif path == "/api/cover":
                self._send_cover()
            elif path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                cache = "no-cache" if name.endswith(".html") else "max-age=86400"
                self._send(200, _static(name), ctype, cache)
            else:
                self._json(404, {"ok": False, "error": "Nicht gefunden."})

        do_HEAD = do_GET

        def do_POST(self):
            # Erst den Inhalt lesen: sonst bringt ein abgelehnter Request die
            # nächste Anfrage auf derselben (Keep-Alive-)Verbindung durcheinander.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > 10_000:
                self.close_connection = True
                self._json(413, {"ok": False, "error": "Anfrage zu groß oder ungültig."})
                return
            raw = self.rfile.read(length) if length else b""
            if not self._guard():
                return
            if self.headers.get("X-Sonos-Tool") != "1":
                self._json(403, {"ok": False, "error": "Fehlender Header X-Sonos-Tool."})
                return
            path = self.path.split("?", 1)[0]
            if not path.startswith("/api/"):
                self._json(404, {"ok": False, "error": "Nicht gefunden."})
                return
            try:
                body = json.loads(raw) if raw else {}
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                self._json(400, {"ok": False, "error": "Ungültiges JSON."})
                return
            self._json(*app.handle(path.removeprefix("/api/"), body, forwarded=self._forwarded()))

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, *args, max_connections: int | None = None, **kwargs):
        self._slots = threading.BoundedSemaphore(max_connections or MAX_CONNECTIONS)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):   # zu viele offene Verbindungen
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def bind_host(cfg: Config) -> str:
    # "auto": auf allen IPv4-Netzwerkkarten lauschen. Das übersteht WLAN-Wechsel
    # und neue IP-Adressen; der Zugriffsfilter lässt trotzdem nur das LAN herein.
    return "0.0.0.0" if cfg.web.host in ("auto", "") else cfg.web.host


def create_server(cfg: Config, app: App | None = None, log: Callable[[str], None] | None = None) -> Server:
    app = app or App(cfg)
    log = log or (lambda m: print(time.strftime("%Y-%m-%d %H:%M:%S"), m, flush=True))
    host = bind_host(cfg)
    try:
        return Server((host, cfg.web.port), make_handler(app, log))
    except OSError as exc:
        if exc.errno in (48, 98):  # macOS / Linux: Address already in use
            raise ToolError(
                f"Port {cfg.web.port} ist schon belegt.",
                "Läuft die Web-Oberfläche schon im Hintergrund? (sonos web status) "
                "Sonst in der Konfiguration [web] port ändern.",
            ) from None
        if exc.errno in (49, 99):  # Can't assign requested address
            raise ToolError(f"Die Adresse {host} gehört nicht zu diesem Rechner.",
                            "In der Konfiguration [web] host = \"auto\" setzen.") from None
        raise


def urls(cfg: Config) -> list[str]:
    out = []
    ip = primary_ip()  # Fernseher: gleiche Adresse + /tv
    if ip:
        out.append(f"http://{ip}:{cfg.web.port}")
    name = bonjour_name()
    if name:
        out.append(f"http://{name}:{cfg.web.port}")
    return out


def serve(cfg: Config) -> None:
    server = create_server(cfg)
    print(f"Sonos-Web-Oberfläche läuft (Version {__version__}). Im Browser öffnen:", flush=True)
    for u in urls(cfg):
        print(f"  {u}", flush=True)
    print("Beenden mit Strg+C.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeendet.")
    finally:
        server.server_close()


if __name__ == "__main__":  # pragma: no cover
    from .config import load
    serve(load())
    sys.exit(0)
