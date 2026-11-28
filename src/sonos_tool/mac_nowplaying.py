"""Was spielt gerade auf diesem Mac?

1. „Läuft gerade“ von macOS (jede App: Spotify, Musik, Safari, Chrome, Podcasts …),
   abgefragt über /usr/bin/perl (nowplaying.pl) – siehe Erklärung dort.
2. Cover: bei Spotify/Musik direkt aus der App (AppleScript), sonst das Bild, das
   macOS kennt (z. B. YouTube-Vorschaubild).
3. Rückfall, falls Apple die Abfrage sperrt: Spotify und Musik per AppleScript.

Wird nur gebraucht, wenn der Mac selbst per AirPlay an die Brücke sendet: macOS
schickt dabei keine Titelinfos mit, also fragen wir die abspielende App direkt.

  * Nur Apps, die bereits laufen, werden gefragt („is running“ startet nichts), und
    nur eine App, die gerade wirklich spielt, wird angezeigt (pausiert zählt nicht).
  * Cover: Musik liefert die Bilddaten direkt, Spotify eine Bildadresse (Spotify-CDN).
    Beides wird einmal pro Titel als Datei gespeichert.
  * Beim ersten Mal fragt macOS nach der Berechtigung „Automation“
    (Python → Spotify bzw. Musik). Ohne sie gibt es nur „Wiedergabe vom Mac“.
  * Ergebnisse werden 2 s zwischengespeichert, damit Menü und Web-Oberfläche
    nicht ständig AppleScript starten.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import paths

CACHE_SECONDS = 2.0
SEP = "␟"   # Trennzeichen, das in Titeln nicht vorkommt

_SPOTIFY = f'''
if application id "com.spotify.client" is running then
  tell application id "com.spotify.client"
    set s to player state as text
    if s is "playing" or s is "paused" then
      set t to current track
      return "spotify{SEP}" & s & "{SEP}" & (name of t) & "{SEP}" & (artist of t) & "{SEP}" & (album of t) & "{SEP}" & (artwork url of t) & "{SEP}" & (id of t)
    end if
  end tell
end if
return ""
'''

# argv: 1 = Pfad für das Cover, 2 = persistent ID des zuletzt gespeicherten Covers
_MUSIC = f'''
on run argv
  set coverPath to item 1 of argv
  set knownID to item 2 of argv
  if application id "com.apple.Music" is running then
    tell application id "com.apple.Music"
      set s to player state as text
      if s is "playing" or s is "paused" then
        set t to current track
        set pid to persistent ID of t
        if pid is not knownID then
          try
            set d to raw data of artwork 1 of t
            set f to open for access (POSIX file coverPath) with write permission
            set eof f to 0
            write d to f
            close access f
          on error
            try
              close access (POSIX file coverPath)
            end try
            do shell script "rm -f " & quoted form of coverPath
          end try
        end if
        return "music{SEP}" & s & "{SEP}" & (name of t) & "{SEP}" & (artist of t) & "{SEP}" & (album of t) & "{SEP}{SEP}" & pid
      end if
    end tell
  end if
  return ""
end run
'''

_lock = threading.Lock()
_cache: tuple[float, dict | None] = (0.0, None)
_music_cover_id = ""
_spotify_cover_url = ""
_permission_problem = ""


def cover_dir() -> Path:
    d = paths.app_dir() / "covers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _osascript(script: str, *args: str) -> tuple[str, str]:
    try:
        r = subprocess.run(["osascript", "-e", script, *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "", str(exc)
    return r.stdout.strip(), r.stderr.strip()


def _parse(line: str) -> dict | None:
    parts = line.split(SEP)
    if len(parts) < 7:
        return None
    app, state, title, artist, album, art_url, track_id = parts[:7]
    return {"app": app, "state": state, "title": title, "artist": artist, "album": album,
            "art_url": art_url, "id": track_id}


def _note_permission(stderr: str, app: str) -> None:
    global _permission_problem
    if "-1743" in stderr or "not allowed" in stderr.lower() or "nicht erlaubt" in stderr.lower():
        _permission_problem = (f"Kein Zugriff auf {app}: Systemeinstellungen → Datenschutz & Sicherheit → "
                               f"Automation → Python → {app} einschalten.")


def permission_hint() -> str:
    return _permission_problem


def _spotify_cover(url: str) -> Path | None:
    global _spotify_cover_url
    path = cover_dir() / "mac-spotify.jpg"
    if not url.startswith("https://"):
        return None
    if url == _spotify_cover_url and path.exists():
        return path
    try:
        # requests statt urllib: bringt eigene Zertifikate mit (certifi). Das Python von
        # python.org hat ohne „Install Certificates“ keine, dann scheitert jedes HTTPS.
        import requests
        r = requests.get(url, timeout=4)
        r.raise_for_status()
        if not r.headers.get("Content-Type", "").startswith("image/"):
            return None
        path.write_bytes(r.content[:3_000_000])
        _spotify_cover_url = url
        return path
    except Exception:  # noqa: BLE001 - dann ohne Cover
        return None


_UNAVAILABLE = object()
_SPOTIFY_ID, _MUSIC_ID = "com.spotify.client", "com.apple.Music"


def _helper_script() -> str:
    from importlib import resources
    return str(resources.files("sonos_tool").joinpath("nowplaying.pl"))


def _query_system():
    """„Läuft gerade“ von macOS (jede App, auch Browser) über /usr/bin/perl.

    Gibt dict, None (nichts spielt) oder _UNAVAILABLE (Abfrage geht nicht) zurück.
    """
    import json
    cover = cover_dir() / "mac-system.img"
    try:
        r = subprocess.run(["/usr/bin/perl", _helper_script(), str(cover)],
                           capture_output=True, text=True, timeout=5)
        data = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return _UNAVAILABLE
    if not data.get("ok"):
        return _UNAVAILABLE
    if not data.get("playing"):
        return None
    bundle = data.get("bundle") or ""
    return {
        "app": bundle, "app_label": data.get("app") or "einer App", "state": "playing",
        "title": data.get("title") or "", "artist": data.get("artist") or "", "album": data.get("album") or "",
        "art_url": data.get("artwork_url") or "", "cover_path": data.get("cover") or "",
        "id": f"{bundle}|{data.get('title')}|{data.get('artist')}",
    }


def _download_cover(url: str, name: str) -> str:
    """Bild per HTTPS laden (requests: eigene Zertifikate). Leer bei Fehler."""
    path = cover_dir() / name
    try:
        import requests
        r = requests.get(url, timeout=4)
        r.raise_for_status()
        if not r.headers.get("Content-Type", "").startswith("image/"):
            return ""
        path.write_bytes(r.content[:3_000_000])
        return str(path)
    except Exception:  # noqa: BLE001
        return ""


def _app_cover(bundle: str) -> str:
    """Cover direkt aus Spotify bzw. Musik (AppleScript). Leer, wenn nicht möglich."""
    global _music_cover_id
    if bundle == _SPOTIFY_ID:
        out, err = _osascript(_SPOTIFY)
        if err:
            _note_permission(err, "Spotify")
        info = _parse(out) if out else None
        cover = _spotify_cover(info["art_url"]) if info else None
        return str(cover) if cover else ""
    if bundle == _MUSIC_ID:
        music_cover = cover_dir() / "mac-music.img"
        out, err = _osascript(_MUSIC, str(music_cover), _music_cover_id)
        if err:
            _note_permission(err, "Musik")
        info = _parse(out) if out else None
        if info:
            _music_cover_id = info["id"]
            return str(music_cover) if music_cover.exists() else ""
    return ""


_system_cover_id = ""
_app_cover_cache: dict = {}      # {'id': Titel-Kennung, 'path': Cover-Datei} für Spotify/Musik


def _query() -> dict | None:
    global _system_cover_id
    if sys.platform != "darwin":
        return None
    info = _query_system()
    if info is _UNAVAILABLE:
        info = _query_apps()                      # Rückfall: nur Spotify/Musik
    elif info is not None:
        if info["app"] in (_SPOTIFY_ID, _MUSIC_ID):
            # AppleScript nur beim Titelwechsel (kostet 0,1–0,5 s) – sonst Cover von vorher
            if _app_cover_cache.get("id") == info["id"]:
                info["cover_path"] = _app_cover_cache["path"]
            else:
                info["cover_path"] = _app_cover(info["app"])
                _app_cover_cache.update(id=info["id"], path=info["cover_path"])
        elif not info["cover_path"] and info["art_url"].startswith("https://"):
            if info["id"] != _system_cover_id:
                info["cover_path"] = _download_cover(info["art_url"], "mac-system-url.img")
            else:
                existing = cover_dir() / "mac-system-url.img"
                info["cover_path"] = str(existing) if existing.exists() else ""
        _system_cover_id = info["id"]
    if not info:
        return None
    if info.get("cover_path"):
        # Version fürs Neuladen im Browser: ändert sich mit jedem Titel
        info["cover_key"] = hashlib.sha1(f"{info['app']}:{info['id']}".encode()).hexdigest()[:12]
    return info


def _query_apps() -> dict | None:
    """Rückfall ohne macOS-Abfrage: Spotify und Musik direkt per AppleScript fragen."""
    global _music_cover_id
    candidates = []
    out, err = _osascript(_SPOTIFY)
    if err:
        _note_permission(err, "Spotify")
    elif (info := _parse(out)):
        candidates.append(info)
    music_cover = cover_dir() / "mac-music.img"
    out, err = _osascript(_MUSIC, str(music_cover), _music_cover_id)
    if err:
        _note_permission(err, "Musik")
    elif (info := _parse(out)):
        _music_cover_id = info["id"]
        info["cover_path"] = str(music_cover) if music_cover.exists() else ""
        candidates.append(info)
    # Nur Apps, die wirklich gerade spielen: Ist Spotify pausiert und der Ton kommt z. B.
    # aus Safari, darf nicht Spotify angezeigt werden.
    playing = [c for c in candidates if c["state"] == "playing"]
    if not playing:
        return None
    best = playing[0]
    if best["app"] == "spotify":
        cover = _spotify_cover(best.get("art_url", ""))
        best["cover_path"] = str(cover) if cover else ""
    best["app_label"] = {"spotify": "Spotify", "music": "Musik"}[best["app"]]
    return best


_COMMANDS = {"next": "next track", "previous": "previous track", "playpause": "playpause",
             "play": "play", "pause": "pause"}
_CONTROLLABLE = {_SPOTIFY_ID: "Spotify", _MUSIC_ID: "Musik", "spotify": "Spotify", "music": "Musik"}


def controllable(app: str) -> bool:
    """Lässt sich diese Mac-App fernsteuern? (Spotify und Musik per AppleScript)"""
    return app in _CONTROLLABLE


def control(command: str) -> bool:
    """Befehl an die gerade spielende Mac-App senden. True, wenn gesendet.

    Nötig, weil die Brücke Pause/Weiter nicht an den Mac weitergeben kann
    (AirConnect: „remote control … unreachable“).
    """
    global _cache
    info = _cache[1] if _cache[1] else now_playing()
    if not info or not controllable(info.get("app", "")) or command not in _COMMANDS:
        return False
    bundle = _SPOTIFY_ID if info["app"] in (_SPOTIFY_ID, "spotify") else _MUSIC_ID
    out, err = _osascript(f'tell application id "{bundle}" to {_COMMANDS[command]}')
    if err:
        _note_permission(err, _CONTROLLABLE[bundle])
        return False
    _cache = (0.0, None)                  # nächste Abfrage frisch (neuer Titel/Zustand)
    return True


def now_playing() -> dict | None:
    """{'app', 'app_label', 'state', 'title', 'artist', 'album', 'cover_path', 'cover_key'} oder None."""
    global _cache
    with _lock:
        stamp, value = _cache
        if time.time() - stamp < CACHE_SECONDS:
            return value
        value = _query()
        _cache = (time.time(), value)
        return value
