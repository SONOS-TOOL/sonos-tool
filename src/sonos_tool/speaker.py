"""Lautsprecher finden und steuern (über SoCo / lokale Sonos-UPnP-API).

Suchreihenfolge:
  1. automatische Suche im Netz (Multicast/SSDP)
  2. IP aus der Konfiguration ([speaker] ip)
  3. zuletzt erfolgreich benutzte IP (state.json)
  4. Scan des lokalen Subnetzes (hilft, wenn der Router Multicast blockiert)
"""

from __future__ import annotations

import functools
import json
import socket
import threading
import time
from dataclasses import asdict, dataclass
from typing import Callable, Iterable

from . import paths
from .config import Config
from .errors import SpeakerError, SpeakerUnreachable

try:  # SoCo ist die einzige externe Abhängigkeit
    import soco
    import soco.config as soco_config
    from soco.exceptions import SoCoException, SoCoUPnPException
except ImportError:  # pragma: no cover - nur wenn die Installation kaputt ist
    soco = None
    SoCoException = SoCoUPnPException = Exception

try:
    from requests.exceptions import RequestException
except ImportError:  # pragma: no cover
    RequestException = OSError

if soco is not None:
    # Standard wären 20 s – zu lang, wenn der Lautsprecher aus ist.
    soco_config.REQUEST_TIMEOUT = 6.0


STATE_LABELS = {
    "PLAYING": "spielt",
    "PAUSED_PLAYBACK": "pausiert",
    "STOPPED": "gestoppt",
    "TRANSITIONING": "lädt …",
    "NO_MEDIA_PRESENT": "nichts geladen",
}

# UPnP-Fehlercodes, die der Sonos zurückgibt, in verständlicher Form
UPNP_ERRORS = {
    "701": "Das geht mit der aktuellen Quelle nicht.",
    "711": "Das geht mit der aktuellen Quelle nicht.",
    "712": "Das geht mit der aktuellen Quelle nicht.",
    "714": "Dieses Audioformat kann der Play:1 nicht abspielen.",
    "716": "Die Adresse wurde nicht gefunden.",
    "800": "Der Lautsprecher ist in einer Gruppe – bitte den Gruppen-Koordinator steuern.",
}


@dataclass
class Status:
    name: str
    ip: str
    model: str
    state: str          # PLAYING, PAUSED_PLAYBACK, …
    state_label: str    # deutsch
    volume: int
    muted: bool
    title: str
    artist: str
    album: str
    album_art: str
    position: str
    duration: str
    source: str
    can_skip: bool
    cover_path: str = ""   # lokales Cover (AirPlay vom Mac), sonst leer
    cover_key: str = ""    # ändert sich pro Titel (fürs Neuladen im Browser)

    def to_dict(self) -> dict:
        return asdict(self)


def _sender_kind(ip: str | None, own_ips) -> str:
    """„mac“ (dieser Rechner), „iphone“, „ipad“, „other-mac“ oder „other“."""
    if not ip:
        return "other"
    if ip in set(own_ips) or ip.startswith("127."):
        return "mac"
    from .airplay_meta import device_name
    name = device_name(ip).lower().replace(" ", "")
    for kind in ("iphone", "ipad"):
        if kind in name:
            return kind
    if "mac" in name:
        return "other-mac"
    return "other"


_SENDER_LABEL = {
    "mac": "Wiedergabe vom Mac", "iphone": "Wiedergabe vom iPhone", "ipad": "Wiedergabe vom iPad",
    "other-mac": "Wiedergabe von einem anderen Mac", "other": "Wiedergabe über AirPlay",
}


def _airplay_info(own_ips) -> dict:
    """Titel/Interpret/Album/Cover für AirPlay über die Brücke.

    Mac (dieser Rechner): direkt aus Spotify bzw. Musik (mit Cover).
    Andere Geräte: Titelinfos, die das Gerät per AirPlay mitschickt – sonst nur
    „Wiedergabe vom iPhone“ o. ä. (kein Cover, spart Ressourcen).
    """
    info = {"title": "Musik über AirPlay", "artist": "", "album": "", "source": "AirPlay",
            "cover_path": "", "cover_key": ""}
    try:
        from .airplay_meta import session
        sess = session()
    except Exception:  # noqa: BLE001 - reine Zusatzinfo
        sess = None
    if not sess:
        return info
    kind = _sender_kind(sess.get("sender"), own_ips)
    label = _SENDER_LABEL[kind]
    info["source"] = "AirPlay · " + label.replace("Wiedergabe ", "")
    if kind == "mac":
        try:
            from .mac_nowplaying import now_playing
            mac = now_playing()
        except Exception:  # noqa: BLE001
            mac = None
        from .mac_nowplaying import controllable
        # Weiter/Zurück gehen nur, wenn das Tool die Mac-App fernsteuern kann
        info["can_skip"] = bool(mac and controllable(mac.get("app", "")))
        if mac and (mac["title"] or mac["artist"]):
            info.update(title=mac["title"], artist=mac["artist"], album=mac["album"],
                        cover_path=mac.get("cover_path", ""), cover_key=mac.get("cover_key", ""))
            info["source"] = f"AirPlay · {mac['app_label']} auf dem Mac"
            return info
    meta = sess.get("meta")
    if meta and (meta["title"] or meta["artist"]):
        info.update(title=meta["title"] or label, artist=meta["artist"], album=meta["album"])
    else:
        info["title"] = label
    return info


def _require_soco():
    if soco is None:
        raise SpeakerError(
            "Die Bibliothek 'soco' ist nicht installiert.",
            "Führe install.sh erneut aus.",
        )


def local_ips() -> set[str]:
    """IPv4-Adressen dieses Rechners (ohne 127.x)."""
    ips: set[str] = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # nur Routing-Abfrage, es wird nichts gesendet
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return ips


def primary_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def classify_source(uri: str, own_ips: Iterable[str] = ()) -> tuple[str, bool]:
    """Gibt (Quelle, Weiter/Zurück möglich?) zurück."""
    if not uri:
        return "keine", False
    if uri.startswith("x-rincon-queue:"):
        return "Sonos-Warteschlange", True
    if uri.startswith(("x-rincon-mp3radio:", "x-sonosapi-stream:", "aac:", "hls-radio:")):
        return "Radio", False
    if uri.startswith("x-rincon:"):
        return "Gruppe", False
    if uri.startswith("x-sonos-vli:"):
        # "Virtual Line-In": Spotify Connect, AirPlay (Sonos-eigenes) u. ä.
        service = uri.split(",", 1)[1].split(":", 1)[0].lower() if "," in uri else ""
        names = {"spotify": "Spotify Connect", "airplay": "AirPlay", "tidal": "TIDAL Connect"}
        return names.get(service, "Streaming-Dienst"), True
    if uri.startswith(("http://", "https://")):
        host = uri.split("//", 1)[1].split("/", 1)[0].split(":", 1)[0]
        if host in set(own_ips):
            # AirConnect und `sonos play <datei>` liefern vom eigenen Rechner aus
            return "AirPlay-Brücke / dieser Rechner", True
        return "Stream", False
    if uri.startswith("x-sonos-htastream:"):
        return "TV", False
    return "andere", False


def _friendly(exc: Exception, ip: str) -> SpeakerError:
    if isinstance(exc, SoCoUPnPException):
        code = str(getattr(exc, "error_code", ""))
        msg = UPNP_ERRORS.get(code, f"Der Lautsprecher hat den Befehl abgelehnt (UPnP-Fehler {code}).")
        hint = ""
        if code in ("701", "711", "712"):
            hint = ("Bei AirPlay: Weiter/Zurück/Play am iPhone bzw. Mac bedienen. "
                    "Bei Radio gibt es kein Weiter/Zurück.")
        return SpeakerError(msg, hint)
    if isinstance(exc, (RequestException, OSError, TimeoutError)):
        return SpeakerUnreachable(
            f"Der Lautsprecher unter {ip} antwortet nicht.",
            "Ist er eingeschaltet und im selben WLAN? Ändert sich die IP, hilft "
            "eine feste IP im Router oder `sonos discover`.",
        )
    if isinstance(exc, SoCoException):
        return SpeakerError(f"Sonos-Fehler: {exc}")
    return SpeakerError(f"Unerwarteter Fehler: {exc}")


def _wrap(method: Callable) -> Callable:
    @functools.wraps(method)
    def inner(self: "Speaker", *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except SpeakerError:
            raise
        except Exception as exc:  # noqa: BLE001 - alles in verständliche Meldung übersetzen
            raise _friendly(exc, self.ip) from exc
    return inner


class Speaker:
    """Dünne Hülle um soco.SoCo mit deutschen Fehlermeldungen und Lautstärke-Limit."""

    def __init__(self, device, cfg: Config):
        self.device = device
        self.cfg = cfg
        self.ip = device.ip_address
        self._model: str | None = None

    # --- Hilfen -----------------------------------------------------------
    COORDINATOR_TTL = 60.0   # Gruppen ändern sich selten – Abfrage kostet ~160 ms

    def _coordinator(self):
        """Transportbefehle gehen in einer Gruppe an den Koordinator (1 min zwischengespeichert)."""
        cached = getattr(self, "_coord_cache", None)
        if cached and time.time() - cached[0] < self.COORDINATOR_TTL:
            return cached[1]
        coord = self.device
        try:
            group = self.device.group
            if group is not None and group.coordinator is not None:
                coord = group.coordinator
        except Exception:  # noqa: BLE001 - ohne Gruppeninfo einfach direkt steuern
            pass
        self._coord_cache = (time.time(), coord)
        return coord

    def clamp(self, value: int) -> int:
        return max(0, min(int(value), self.cfg.volume.max))

    # --- Infos ------------------------------------------------------------
    @property
    @_wrap
    def name(self) -> str:
        return self.device.player_name

    @_wrap
    def model(self) -> str:
        if self._model is None:
            info = self.device.get_speaker_info()
            self._model = info.get("model_name") or "Sonos"
        return self._model

    @_wrap
    def status(self) -> Status:
        coord = self._coordinator()
        transport = coord.get_current_transport_info()
        track = coord.get_current_track_info()
        state = transport.get("current_transport_state", "")
        uri = track.get("uri", "") or ""
        source, can_skip = classify_source(uri, local_ips())
        title = track.get("title") or ""
        # Bei Streams ohne Titel steht oft nur die Adresse drin
        if title.startswith(("http://", "https://", "x-")):
            title = ""
        artist = track.get("artist") or ""
        album = track.get("album") or ""
        cover_path = cover_key = ""
        # AirPlay über die Brücke: Titelinfos kommen vom Absender, nicht vom Sonos
        if title.startswith("Streaming from AirConnect"):
            ap = _airplay_info(local_ips())
            title, artist, album = ap["title"], ap["artist"], ap["album"]
            source = ap["source"]
            cover_path, cover_key = ap["cover_path"], ap["cover_key"]
            if "can_skip" in ap:
                can_skip = ap["can_skip"]
        return Status(
            name=self.device.player_name,
            ip=self.ip,
            model=self.model(),
            state=state,
            state_label=STATE_LABELS.get(state, state.lower() or "unbekannt"),
            volume=int(self.device.volume),
            muted=bool(self.device.mute),
            title=title,
            artist=artist,
            album=album,
            album_art=track.get("album_art") or "",
            position=track.get("position") or "",
            duration=track.get("duration") or "",
            source=source,
            can_skip=can_skip,
            cover_path=cover_path,
            cover_key=cover_key,
        )

    # --- Transport --------------------------------------------------------
    def _mac_route(self, command: str) -> bool:
        """Spielt der Mac per AirPlay über die Brücke, geht der Befehl direkt an die Mac-App
        (die Brücke kann ihn nicht an den Mac weitergeben). True = erledigt."""
        try:
            from .airplay_meta import session
            sess = session()
            if not sess or _sender_kind(sess.get("sender"), local_ips()) != "mac":
                return False
            from .mac_nowplaying import control
            return control(command)
        except Exception:  # noqa: BLE001 - dann klassisch über den Sonos
            return False

    @_wrap
    def play(self) -> None:
        if self._mac_route("play"):
            return
        self._coordinator().play()

    @_wrap
    def pause(self) -> None:
        if self._mac_route("pause"):
            return
        coord = self._coordinator()
        try:
            coord.pause()
        except SoCoUPnPException:
            coord.stop()  # manche Radiosender können nur stoppen

    @_wrap
    def stop(self) -> None:
        self._coordinator().stop()

    @_wrap
    def toggle(self) -> str:
        coord = self._coordinator()
        state = coord.get_current_transport_info().get("current_transport_state")
        if self._mac_route("playpause"):
            return "pausiert" if state == "PLAYING" else "spielt"
        if state == "PLAYING":
            self.pause()
            return "pausiert"
        coord.play()
        return "spielt"

    @_wrap
    def next(self) -> None:
        if self._mac_route("next"):
            return
        self._coordinator().next()

    @_wrap
    def previous(self) -> None:
        if self._mac_route("previous"):
            return
        self._coordinator().previous()

    # --- Lautstärke -------------------------------------------------------
    @_wrap
    def get_volume(self) -> int:
        return int(self.device.volume)

    @_wrap
    def set_volume(self, value: int) -> int:
        value = self.clamp(value)
        self.device.volume = value
        return value

    @_wrap
    def change_volume(self, delta: int) -> int:
        return self.set_volume(int(self.device.volume) + delta)

    @_wrap
    def set_mute(self, muted: bool) -> None:
        self.device.mute = muted

    @_wrap
    def toggle_mute(self) -> bool:
        new = not bool(self.device.mute)
        self.device.mute = new
        return new

    # --- Klang (Equalizer) ------------------------------------------------
    EQ_MIN, EQ_MAX = -10, 10

    @_wrap
    def eq(self) -> dict:
        """Aktuelle Klangeinstellungen: {'bass': int, 'treble': int, 'loudness': bool}."""
        return {
            "bass": int(self.device.bass),
            "treble": int(self.device.treble),
            "loudness": bool(self.device.loudness),
        }

    @_wrap
    def set_eq(self, bass: int | None = None, treble: int | None = None,
               loudness: bool | None = None) -> dict:
        """Setzt einzelne Werte (Bass/Höhen werden auf -10…+10 begrenzt)."""
        if bass is not None:
            self.device.bass = max(self.EQ_MIN, min(self.EQ_MAX, int(bass)))
        if treble is not None:
            self.device.treble = max(self.EQ_MIN, min(self.EQ_MAX, int(treble)))
        if loudness is not None:
            self.device.loudness = bool(loudness)
        return self.eq()

    @_wrap
    def change_eq(self, which: str, delta: int) -> dict:
        current = self.eq()[which]
        return self.set_eq(**{which: current + delta})

    def apply_preset(self, key: str) -> dict:
        """Preset setzen (nur Bass/Höhen)."""
        _name, bass, treble = EQ_PRESETS[key]
        return self.set_eq(bass=bass, treble=treble)

    def neutral_eq(self) -> dict:
        """Neutraler Klang: Bass 0, Höhen 0, Loudness an (gehörrichtig bei leiser Wiedergabe)."""
        return self.set_eq(bass=0, treble=0, loudness=True)

    # --- Abspielen von URLs -----------------------------------------------
    @_wrap
    def play_uri(self, uri: str, title: str = "", radio: bool = False) -> None:
        self._coordinator().play_uri(uri, title=title, force_radio=radio)


# Klang-Presets: Der Play:1 hat nur Bass und Höhen (-10…+10); Loudness bleibt unberührt.
# Schlüssel = Kurzname für die Kommandozeile, Werte = (Anzeigename, Bass, Höhen).
EQ_PRESETS: dict[str, tuple[str, int, int]] = {
    "neutral": ("Neutral", 0, 0),
    "rock": ("Rock", 4, 3),
    "pop": ("Pop", 2, 3),
    "hiphop": ("Hip-Hop", 6, 1),
    "elektronisch": ("Elektronisch", 5, 4),
    "jazz": ("Jazz", 1, 3),
    "klassik": ("Klassik", 0, 2),
    "akustik": ("Akustik", 1, 1),
    "sprache": ("Sprache / Podcast", -3, 3),
    "bassboost": ("Bass-Boost", 8, 0),
}
CUSTOM_PRESET = "Benutzerdefiniert"


def preset_for(eq: dict) -> str | None:
    """Schlüssel des Presets, das zu den aktuellen Werten passt – sonst None (benutzerdefiniert)."""
    for key, (_name, bass, treble) in EQ_PRESETS.items():
        if eq.get("bass") == bass and eq.get("treble") == treble:
            return key
    return None


def find_preset(name: str) -> str:
    """Kurzname oder Anzeigename → Schlüssel (Groß-/Kleinschreibung, Bindestriche egal)."""
    norm = lambda s: s.lower().replace("-", "").replace(" ", "").replace("/", "")
    wanted = norm(name)
    for key, (display, _b, _t) in EQ_PRESETS.items():
        if wanted in (norm(key), norm(display)) or (wanted and norm(display).startswith(wanted)):
            return key
    from .errors import ToolError
    names = ", ".join(EQ_PRESETS)
    raise ToolError(f"Preset „{name}“ gibt es nicht.", f"Verfügbar: {names}")


def format_eq(eq: dict) -> str:
    """z. B. „Bass +3 · Höhen +1 · Loudness an“."""
    def signed(v):
        return f"+{v}" if v > 0 else str(v)
    key = preset_for(eq)
    preset = EQ_PRESETS[key][0] if key else CUSTOM_PRESET
    return (f"{preset} – Bass {signed(eq['bass'])} · Höhen {signed(eq['treble'])} · "
            f"Loudness {'an' if eq['loudness'] else 'aus'}")


# ---------------------------------------------------------------------------
# Suche
# ---------------------------------------------------------------------------

def _load_last_ip() -> str | None:
    try:
        return json.loads(paths.state_file().read_text()).get("last_ip")
    except (OSError, ValueError, AttributeError):
        return None


def _save_last_ip(ip: str) -> None:
    try:
        f = paths.state_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"last_ip": ip, "saved": int(time.time())}))
    except OSError:
        pass  # nur ein Cache – Fehler hier sind egal


def _probe(ip: str):
    """Prüft, ob unter `ip` ein Sonos antwortet. Gibt SoCo-Objekt oder None zurück."""
    try:
        dev = soco.SoCo(ip)
        dev.player_name  # löst eine echte Anfrage aus
        return dev
    except Exception:  # noqa: BLE001
        return None


def _pick(devices, wanted: str):
    devices = sorted(devices, key=lambda d: d.player_name.lower())
    if not wanted:
        return devices[0]
    for d in devices:
        if d.player_name.casefold() == wanted.casefold():
            return d
    names = ", ".join(f"„{d.player_name}“" for d in devices)
    raise SpeakerError(
        f"Kein Lautsprecher namens „{wanted}“ gefunden. Gefunden wurden: {names}.",
        "Trage in der Konfiguration bei [speaker] name einen dieser Namen ein (oder lass ihn leer).",
    )


def discover_all(timeout: float = 5, scan: bool = True) -> list:
    """Alle Sonos-Geräte im Netz (für `sonos discover`)."""
    _require_soco()
    found = soco.discover(timeout=timeout, include_invisible=False) or set()
    if not found and scan:
        found = soco.discover(timeout=timeout, include_invisible=False,
                              allow_network_scan=True) or set()
    return sorted(found, key=lambda d: d.player_name.lower())


def find(cfg: Config, log: Callable[[str], None] | None = None) -> Speaker:
    """Findet den Lautsprecher oder wirft SpeakerError mit Tipp."""
    _require_soco()
    say = log or (lambda _msg: None)
    wanted = cfg.speaker.name.strip()

    # 0. feste IP ohne Suche (prefer_ip = true oder `sonos --ip …`)
    if cfg.speaker.prefer_ip:
        dev = _probe(cfg.speaker.ip)
        if dev is None:
            raise SpeakerUnreachable(
                f"Der Lautsprecher unter {cfg.speaker.ip} antwortet nicht.",
                "Ist er eingeschaltet? Stimmt die IP noch? Ohne feste IP suchen: "
                "in der Konfiguration prefer_ip = false setzen bzw. --ip weglassen.",
            )
        _save_last_ip(cfg.speaker.ip)
        return Speaker(dev, cfg)

    # 1. Multicast-Suche
    try:
        found = soco.discover(timeout=cfg.speaker.discovery_timeout, include_invisible=False)
    except OSError as exc:
        say(f"Automatische Suche fehlgeschlagen: {exc}")
        found = None
    if found:
        dev = _pick(found, wanted)
        _save_last_ip(dev.ip_address)
        return Speaker(dev, cfg)

    # 2./3. feste bzw. zuletzt bekannte IP
    for label, ip in (("IP aus der Konfiguration", cfg.speaker.ip), ("zuletzt bekannte IP", _load_last_ip())):
        if not ip:
            continue
        say(f"Automatische Suche ohne Ergebnis – versuche {label} {ip} …")
        dev = _probe(ip)
        if dev is not None:
            if wanted and dev.player_name.casefold() != wanted.casefold():
                say(f"Unter {ip} antwortet „{dev.player_name}“, nicht „{wanted}“.")
                continue
            _save_last_ip(ip)
            return Speaker(dev, cfg)

    # 4. Subnetz-Scan
    say("Durchsuche das lokale Netz direkt (dauert ein paar Sekunden) …")
    try:
        found = soco.discover(timeout=cfg.speaker.discovery_timeout, include_invisible=False,
                              allow_network_scan=True)
    except OSError:
        found = None
    if found:
        dev = _pick(found, wanted)
        _save_last_ip(dev.ip_address)
        return Speaker(dev, cfg)

    hint = (
        "Prüfe: Ist der Play:1 an (weißes Licht)? Ist dieser Rechner im selben WLAN "
        "(nicht im Gäste-WLAN)? Unter macOS: Systemeinstellungen → Datenschutz & "
        "Sicherheit → Lokales Netzwerk → Terminal bzw. Python erlauben."
    )
    if not cfg.speaker.ip:
        hint += (" Als Fallback kannst du die IP des Play:1 (steht im Router) in der "
                 f"Konfiguration eintragen: {paths.config_path()} → [speaker] ip")
    else:
        hint += f" Die eingetragene IP {cfg.speaker.ip} antwortet ebenfalls nicht – stimmt sie noch?"
    raise SpeakerError("Kein Sonos-Lautsprecher gefunden.", hint)


class SpeakerCache:
    """Für den Web-Server: Lautsprecher einmal suchen, bei Fehlern neu suchen."""

    def __init__(self, cfg: Config, finder: Callable[[Config], Speaker] = find):
        self.cfg = cfg
        self._finder = finder
        self._speaker: Speaker | None = None
        self._lock = threading.Lock()

    def get(self, refresh: bool = False) -> Speaker:
        with self._lock:
            if refresh or self._speaker is None:
                self._speaker = self._finder(self.cfg)
            return self._speaker

    def run(self, action: Callable[[Speaker], object]):
        """Führt action aus; bei Verbindungsfehler einmal neu suchen und wiederholen."""
        speaker = self.get()
        try:
            return action(speaker)
        except SpeakerUnreachable:
            pass
        return action(self.get(refresh=True))
