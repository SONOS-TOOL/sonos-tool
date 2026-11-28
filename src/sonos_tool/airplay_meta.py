"""Titel, Interpret und Album der laufenden AirPlay-Wiedergabe.

Das iPhone bzw. der Mac schickt diese Infos per AirPlay an die Brücke. AirConnect
gibt sie bei verlustfreiem WAV nicht an den Sonos weiter, schreibt sie aber ins
Log – dort lesen wir sie:

    [20:26:18.192] handle_rtsp:425 [...]: received ANNOUNCE      ← neue Sitzung
    [20:26:18.199] handle_rtsp:425 [...]: received RECORD
    [20:26:19.004] handle_rtsp:611 [...]: received metadata
            artist: Coldplay
            album:  Parachutes
            title:  Yellow
    [20:31:02.100] handle_rtsp:425 [...]: received TEARDOWN      ← Sitzung beendet

Spotify schickt teils Zusatztext („Du hörst auf folgendem Gerät: …“,
„Yellow • Coldplay • Video verfügbar“) – das wird bereinigt.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import paths

_EVENT = re.compile(r"^\[(\d\d:\d\d:\d\d)\.\d+\] .*received (ANNOUNCE|RECORD|TEARDOWN|metadata)\s*$")
_FIELD = re.compile(r"^\s+(artist|album|title):\s?(.*)$")
_START = re.compile(r"Starting airupnp version")
_SENDER = re.compile(r"found ActiveRemote for \S+ at ([0-9.]+):\d+")

# Zusatztexte, die keine Musik-Infos sind (Spotify u. a., deutsch und englisch)
_NOISE_SEGMENTS = {"video verfügbar", "video available", "explicit", "e"}
_DEVICE_PREFIXES = ("du hörst auf folgendem gerät", "listening on", "playing on", "wiedergabe auf")


def _tail(path: Path, max_bytes: int) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    lines = data.splitlines()
    return lines[1:] if size > max_bytes else lines   # erste Zeile evtl. abgeschnitten


def clean(meta: dict) -> dict:
    """Entfernt Geräte-Hinweise und „Video verfügbar“, trennt „Titel • Interpret“."""
    title = meta.get("title", "").strip()
    artist = meta.get("artist", "").strip()
    album = meta.get("album", "").strip()

    if artist.lower().startswith(_DEVICE_PREFIXES):
        artist = ""

    def parts(text: str) -> list[str]:
        return [p.strip() for p in text.split(" • ") if p.strip() and p.strip().lower() not in _NOISE_SEGMENTS]

    title_parts = parts(title)
    artist_parts = parts(artist)
    title = title_parts[0] if title_parts else ""
    if artist_parts:
        artist = " • ".join(artist_parts)
    elif len(title_parts) > 1:
        artist = title_parts[1]       # „Yellow • Coldplay“ → Titel Yellow, Interpret Coldplay
    else:
        artist = ""
    return {"title": title, "artist": artist, "album": album}


_session_cache: dict = {}


def session(log_path: Path | None = None, max_bytes: int = 256_000) -> dict | None:
    """Laufende AirPlay-Sitzung: {'sender': IP oder None, 'meta': {...} oder None}. None = keine Sitzung.

    Das Log wird nur neu ausgewertet, wenn es sich seit dem letzten Mal geändert hat
    (Größe/Änderungszeit) – Menü und Web-Oberfläche fragen ja alle paar Sekunden.
    """
    path = log_path or paths.airupnp_log()
    try:
        st = path.stat()
        stamp = (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return None
    if _session_cache.get("stamp") == stamp:
        return _session_cache["result"]
    result = _parse_session(_tail(path, max_bytes))
    _session_cache.update(stamp=stamp, result=result)
    return result


def _parse_session(lines: list[str]) -> dict | None:
    active = False
    meta: dict | None = None
    sender: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if _START.search(line):                 # Brücke neu gestartet → nichts aktiv
            active, meta, sender = False, None, None
        s = _SENDER.search(line)
        if s and active:
            sender = s.group(1)
        m = _EVENT.match(line)
        if m:
            kind = m.group(2)
            if kind == "ANNOUNCE":
                active, meta, sender = True, None, None
            elif kind == "RECORD":
                active = True
            elif kind == "TEARDOWN":
                active, meta, sender = False, None, None
            elif kind == "metadata":
                fields = {}
                j = i + 1
                while j < len(lines) and (fm := _FIELD.match(lines[j])):
                    fields[fm.group(1)] = fm.group(2)
                    j += 1
                if any(v.strip() for v in fields.values()):
                    cleaned = clean(fields)
                    if cleaned["title"] or cleaned["artist"]:
                        meta = {**cleaned, "since": m.group(1)}
                i = j - 1
        i += 1
    if not active:
        return None
    return {"sender": sender, "meta": meta}


def current(log_path: Path | None = None, max_bytes: int = 256_000) -> dict | None:
    """Nur die Titelinfos der laufenden Sitzung (oder None)."""
    s = session(log_path, max_bytes)
    return s["meta"] if s else None


_names: dict[str, str] = {}


def device_name(ip: str) -> str:
    """Gerätename zur IP über das Heimnetz-DNS (FRITZ!Box: „iPhone-von-Anna.fritz.box“)."""
    if ip not in _names:
        import socket
        try:
            name = socket.gethostbyaddr(ip)[0].split(".")[0]
        except OSError:
            name = ""
        _names[ip] = name.replace("-", " ") if name and not name[0].isdigit() else ""
    return _names[ip]
