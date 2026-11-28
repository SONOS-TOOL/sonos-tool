"""`sonos play <datei|URL>`: Audiodatei oder Webradio direkt auf dem Sonos abspielen.

Für lokale Dateien startet ein kleiner HTTP-Server auf diesem Rechner, von dem
der Sonos die Datei abholt. Er läuft nur, solange der Befehl läuft.
"""

from __future__ import annotations

import mimetypes
import os
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from .errors import ToolError
from .speaker import Speaker, primary_ip

# Formate, die der Play:1 abspielt
SUPPORTED = {".mp3", ".m4a", ".aac", ".flac", ".wav", ".ogg", ".aif", ".aiff", ".wma"}
DIRECT_FILE = re.compile(r"\.(mp3|m4a|aac|flac|wav|ogg|aiff?|wma)(\?.*)?$", re.I)


def is_url(target: str) -> bool:
    return target.startswith(("http://", "https://"))


def looks_like_radio(url: str) -> bool:
    """Webradio (Endlos-Stream) statt einzelner Datei?"""
    return not DIRECT_FILE.search(urllib.parse.urlparse(url).path)


def make_file_handler(path: Path, token: str):
    size = path.stat().st_size
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if path.suffix.lower() == ".flac":
        ctype = "audio/flac"
    url_path = f"/{token}/{urllib.parse.quote(path.name)}"

    class Handler(BaseHTTPRequestHandler):
        server_version = "sonos-tool"

        def log_message(self, *args):  # ruhig bleiben
            pass

        def _range(self):
            header = self.headers.get("Range", "")
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
            if not m:
                return None
            start_s, end_s = m.groups()
            if start_s == "":
                length = int(end_s)
                return max(0, size - length), size - 1
            start = int(start_s)
            end = int(end_s) if end_s else size - 1
            if start >= size:
                return "invalid"
            return start, min(end, size - 1)

        def _send(self, body: bool):
            if self.path.split("?", 1)[0] != url_path:
                self.send_error(404)
                return
            rng = self._range()
            if rng == "invalid":
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            start, end = rng if rng else (0, size - 1)
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if not body:
                return
            with path.open("rb") as f:
                f.seek(start)
                remaining = end - start + 1
                try:
                    while remaining > 0:
                        chunk = f.read(min(64 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Sonos hat abgebrochen (z. B. Pause/Skip)

        def do_GET(self):
            self._send(True)

        def do_HEAD(self):
            self._send(False)

    return Handler, url_path


class FileServer:
    """Liefert genau eine Datei unter einer zufälligen, nicht erratbaren Adresse aus."""

    def __init__(self, path: Path, host: str | None = None):
        self.path = path
        self.host = host or primary_ip()
        if not self.host:
            raise ToolError("Keine Netzwerkverbindung – der Sonos könnte die Datei nicht abholen.")
        token = secrets.token_urlsafe(12)
        handler, self.url_path = make_file_handler(path, token)
        self.httpd = ThreadingHTTPServer((self.host, 0), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}{self.url_path}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def check_file(target: str) -> Path:
    path = Path(os.path.expanduser(target)).resolve()
    if not path.exists():
        raise ToolError(f"Datei nicht gefunden: {path}")
    if not path.is_file():
        raise ToolError(f"Das ist keine Datei: {path}")
    if path.suffix.lower() not in SUPPORTED:
        raise ToolError(
            f"Das Format „{path.suffix or '(ohne Endung)'}“ kann der Play:1 nicht abspielen.",
            "Unterstützt: " + ", ".join(sorted(SUPPORTED)),
        )
    return path


def play(speaker: Speaker, target: str, say: Callable[[str], None] = print) -> None:
    """Spielt URL ab (kehrt sofort zurück) oder Datei (blockiert bis Ende/Strg+C)."""
    if is_url(target):
        radio = looks_like_radio(target)
        speaker.play_uri(target, title=urllib.parse.urlparse(target).netloc, radio=radio)
        say(f"Spielt {'Radio-Stream' if radio else 'Datei'}: {target}")
        return

    path = check_file(target)
    with FileServer(path) as srv:
        speaker.play_uri(srv.url, title=path.stem)
        say(f"Spielt „{path.name}“ auf {speaker.name}.")
        say("Dieses Fenster offen lassen, solange die Datei läuft (Strg+C beendet).")
        _wait_until_finished(speaker, srv.url_path)


def _wait_until_finished(speaker: Speaker, url_path: str) -> None:
    time.sleep(3)
    try:
        while True:
            info = speaker.device.get_current_track_info()
            state = speaker.device.get_current_transport_info().get("current_transport_state")
            if url_path not in (info.get("uri") or ""):
                return  # etwas anderes wird gespielt
            if state == "STOPPED":
                return
            time.sleep(2)
    except KeyboardInterrupt:
        try:
            speaker.stop()
        except ToolError:
            pass
        print("\nGestoppt.")
