"""Konfiguration laden (TOML) mit Standardwerten und klaren Fehlermeldungen."""

from __future__ import annotations

import ipaddress
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .errors import ConfigError


@dataclass
class SpeakerConfig:
    name: str = ""
    ip: str = ""
    discovery_timeout: float = 5
    prefer_ip: bool = False  # true = Suche überspringen, direkt die IP nehmen


@dataclass
class VolumeConfig:
    max: int = 70
    step: int = 5
    # AirPlay: Bei einer neuen Verbindung startet der Play:1 mit dieser Lautstärke statt
    # mit der von iPhone/Mac (0 = aus, dann übernimmt er die Lautstärke des Senders).
    airplay_start: int = 0
    # Volle iPhone/Mac-Lautstärke entspricht airplay_max am Play:1, darunter anteilig.
    airplay_max: int = 100


@dataclass
class WebConfig:
    host: str = "auto"
    port: int = 8080


@dataclass
class BridgeConfig:
    latency: str = "500:300"
    codec: str = "wav"
    stream_type: str = "track"   # broadcast | track | radio – track startet am schnellsten (~1,5 s)
    guard: bool = True           # Rauschschutz (nötig für track + wav, s. guard.py)
    name_format: str = "%s (AirPlay)"
    interface: str = ""
    # Läuft die Brücke auf einem anderen Gerät (z. B. Raspberry Pi), steht hier dessen Adresse,
    # z. B. "sonospi.local" oder "192.168.178.60:8080". Menüleiste und Ein/Aus schalten dann dort.
    remote: str = ""


@dataclass
class Config:
    speaker: SpeakerConfig = field(default_factory=SpeakerConfig)
    volume: VolumeConfig = field(default_factory=VolumeConfig)
    web: WebConfig = field(default_factory=WebConfig)
    bridge: BridgeConfig = field(default_factory=BridgeConfig)
    path: Path | None = None  # woher geladen (None = nur Standardwerte)


_SECTIONS = {
    "speaker": SpeakerConfig,
    "volume": VolumeConfig,
    "web": WebConfig,
    "bridge": BridgeConfig,
}


def load(path: Path | None = None) -> Config:
    """Lädt die Konfiguration. Fehlt die Datei, gelten Standardwerte."""
    path = path or paths.config_path()
    cfg = Config()
    if not path.exists():
        return cfg

    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(
            f"Die Konfigurationsdatei ist fehlerhaft: {path}\n  {exc}",
            "Prüfe Anführungszeichen und Klammern, oder vergleiche mit config.example.toml.",
        ) from exc
    except OSError as exc:
        raise ConfigError(f"Konfigurationsdatei kann nicht gelesen werden: {path} ({exc})") from exc

    for section, cls in _SECTIONS.items():
        values = data.get(section, {})
        if not isinstance(values, dict):
            raise ConfigError(f"[{section}] in {path} muss ein Abschnitt sein.")
        target = getattr(cfg, section)
        for key, value in values.items():
            if not hasattr(target, key):
                known = ", ".join(cls.__dataclass_fields__)
                raise ConfigError(
                    f"Unbekannte Einstellung '{key}' in [{section}] ({path}).",
                    f"Erlaubt sind: {known}",
                )
            default = getattr(target, key)
            setattr(target, key, _coerce(section, key, value, default, path))

    cfg.path = path
    validate(cfg)
    return cfg


def _coerce(section, key, value, default, path):
    expected = type(default)
    if expected is bool:
        if not isinstance(value, bool):
            raise ConfigError(f"[{section}] {key} = {value!r} in {path}: erwartet true oder false.")
        return value
    if expected is float and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, expected) or isinstance(value, bool):
        names = {str: "Text in Anführungszeichen", int: "ganze Zahl", float: "Zahl"}
        raise ConfigError(
            f"[{section}] {key} = {value!r} in {path}: erwartet {names.get(expected, expected.__name__)}."
        )
    return value


def validate(cfg: Config) -> None:
    if cfg.speaker.ip:
        try:
            ipaddress.ip_address(cfg.speaker.ip)
        except ValueError:
            raise ConfigError(
                f"[speaker] ip = \"{cfg.speaker.ip}\" ist keine gültige IP-Adresse.",
                "Beispiel: ip = \"192.168.178.50\"",
            ) from None
    if not 0.5 <= cfg.speaker.discovery_timeout <= 60:
        raise ConfigError("[speaker] discovery_timeout muss zwischen 0.5 und 60 Sekunden liegen.")
    if cfg.speaker.prefer_ip and not cfg.speaker.ip:
        raise ConfigError("[speaker] prefer_ip = true braucht auch eine ip.")
    if not 1 <= cfg.volume.max <= 100:
        raise ConfigError("[volume] max muss zwischen 1 und 100 liegen.")
    if not 1 <= cfg.volume.step <= 50:
        raise ConfigError("[volume] step muss zwischen 1 und 50 liegen.")
    if not 0 <= cfg.volume.airplay_start <= 100:
        raise ConfigError("[volume] airplay_start muss zwischen 0 (aus) und 100 liegen.")
    if not 1 <= cfg.volume.airplay_max <= 100:
        raise ConfigError("[volume] airplay_max muss zwischen 1 und 100 liegen.")
    if not 1024 <= cfg.web.port <= 65535:
        raise ConfigError(
            "[web] port muss zwischen 1024 und 65535 liegen.",
            "Ports unter 1024 bräuchten Administratorrechte.",
        )
    if not re.fullmatch(r"-?\d+(:\d+){0,2}", cfg.bridge.latency):
        raise ConfigError(
            f"[bridge] latency = \"{cfg.bridge.latency}\" hat das falsche Format.",
            "Beispiel: latency = \"500:300\"",
        )
    if not re.fullmatch(r"(flac(:\d)?(/\d+)?|mp3(:\d+)?|aac(:\d+)?|wav|pcm)", cfg.bridge.codec):
        raise ConfigError(
            f"[bridge] codec = \"{cfg.bridge.codec}\" wird nicht unterstützt.",
            "Erlaubt: flac, mp3:320, aac:256, wav, pcm",
        )
    if cfg.bridge.stream_type not in ("broadcast", "track", "radio"):
        raise ConfigError(
            f"[bridge] stream_type = \"{cfg.bridge.stream_type}\" wird nicht unterstützt.",
            "Erlaubt: broadcast, track, radio",
        )
    if (cfg.bridge.stream_type == "track" and cfg.bridge.codec.split(":")[0] in ("wav", "pcm")
            and not cfg.bridge.guard):
        raise ConfigError(
            f"[bridge] stream_type = \"track\" mit codec = \"{cfg.bridge.codec}\" ohne guard ist gefährlich.",
            "Bei einem kurzen WLAN-Aussetzer setzt der Play:1 den Stream dann an einer beliebigen "
            "Byte-Position fort – bei unkomprimiertem Audio entsteht lautes, übersteuertes Rauschen. "
            "guard = true setzen (Rauschschutz) oder stream_type = \"broadcast\" (langsamer).",
        )
    if cfg.bridge.remote and not re.fullmatch(r"[A-Za-z0-9.-]+(:\d{2,5})?", cfg.bridge.remote):
        raise ConfigError(
            f"[bridge] remote = \"{cfg.bridge.remote}\" ist keine gültige Adresse.",
            "Beispiel: remote = \"sonospi.local\" oder \"192.168.178.60:8080\"",
        )
    if "%s" not in cfg.bridge.name_format:
        raise ConfigError(
            "[bridge] name_format muss %s enthalten (dort wird der Raumname eingesetzt)."
        )


def set_value(section: str, key: str, value: str | None, path: Path | None = None) -> Path:
    """Eine Einstellung in der Datei setzen (Text, None = entfernen). Kommentare bleiben erhalten."""
    import json
    path = path or paths.config_path()
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    new_line = None if value is None else f"{key} = {json.dumps(value, ensure_ascii=False)}"
    header = re.compile(r"\s*\[([^\]]+)\]\s*(#.*)?$")
    start = next((i for i, l in enumerate(lines) if (m := header.match(l)) and m.group(1).strip() == section), None)
    if start is None:
        if new_line is not None:
            if lines and lines[-1].strip():
                lines.append("")
            lines += [f"[{section}]", new_line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if header.match(lines[i])), len(lines))
        found = next((i for i in range(start + 1, end) if re.match(rf"\s*{re.escape(key)}\s*=", lines[i])), None)
        if found is not None:
            if new_line is None:
                del lines[found]
            else:
                lines[found] = new_line
        elif new_line is not None:
            insert = end
            while insert > start + 1 and not lines[insert - 1].strip():
                insert -= 1                     # vor Leerzeilen am Abschnittsende einfügen
            lines.insert(insert, new_line)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".neu")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        load(tmp)                               # erst prüfen, dann ersetzen (wirft ConfigError)
    except ConfigError:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(path)
    return path
