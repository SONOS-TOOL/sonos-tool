"""Tonausgabe des Macs: anzeigen, Ton-Einstellungen öffnen, zurück auf die eigenen Lautsprecher.

Hintergrund (getestet auf macOS 26.1):
  * Ein entdecktes AirPlay-Ziel steht zwar in CoreAudio als Ausgabegerät und lässt sich
    als Standardausgabe setzen – macOS baut die AirPlay-Verbindung dann aber nicht auf
    (Wiedergabe scheitert mit 'what', Mac bleibt stumm). Getestet am 28.11.2026; nicht nutzen.
  * Apples AirPlay-Schnittstelle (AVOutputContext) ist für fremde Programme gesperrt, und
    Apples AirPlay-Auswahl (AVRoutePickerView) in einem fremden Programm ignoriert die Auswahl.
  * Deshalb öffnet „Mac-Ton → Play:1“ die Ton-Einstellungen (ein Klick auf „SONOS (AirPlay)“).
    Zurück auf die eingebauten Lautsprecher geht dagegen direkt über CoreAudio.

Nur öffentliche CoreAudio-Funktionen, per ctypes (keine zusätzlichen Pakete).
"""

from __future__ import annotations

import ctypes
import ctypes.util
import struct
import subprocess
import sys
from dataclasses import dataclass

from .errors import ToolError

SOUND_SETTINGS_URL = "x-apple.systempreferences:com.apple.Sound-Settings.extension?output"


def _fourcc(code: str) -> int:
    return struct.unpack(">I", code.encode())[0]


SYSTEM_OBJECT = 1
SCOPE_GLOBAL = _fourcc("glob")
SCOPE_OUTPUT = _fourcc("outp")
TRANSPORT_BUILTIN = _fourcc("bltn")
TRANSPORT_AIRPLAY = _fourcc("airp")


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


_ca = _cf = None


def _libs():
    global _ca, _cf
    if _ca is None:
        if sys.platform != "darwin":
            raise ToolError("Die Mac-Tonausgabe gibt es nur auf dem Mac.")
        _ca = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))
        _cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
        P = ctypes.POINTER
        _ca.AudioObjectGetPropertyDataSize.argtypes = [ctypes.c_uint32, P(_Address), ctypes.c_uint32,
                                                       ctypes.c_void_p, P(ctypes.c_uint32)]
        _ca.AudioObjectGetPropertyData.argtypes = [ctypes.c_uint32, P(_Address), ctypes.c_uint32,
                                                   ctypes.c_void_p, P(ctypes.c_uint32), ctypes.c_void_p]
        _ca.AudioObjectSetPropertyData.argtypes = [ctypes.c_uint32, P(_Address), ctypes.c_uint32,
                                                   ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        _cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
        _cf.CFRelease.argtypes = [ctypes.c_void_p]
    return _ca, _cf


def _get(obj: int, selector: str, scope: int = SCOPE_GLOBAL, ctype=ctypes.c_uint32) -> list:
    ca, _ = _libs()
    addr = _Address(_fourcc(selector), scope, 0)
    size = ctypes.c_uint32(0)
    if ca.AudioObjectGetPropertyDataSize(obj, ctypes.byref(addr), 0, None, ctypes.byref(size)):
        return []
    count = size.value // ctypes.sizeof(ctype)
    if count == 0:
        return []
    buf = (ctype * count)()
    if ca.AudioObjectGetPropertyData(obj, ctypes.byref(addr), 0, None, ctypes.byref(size), buf):
        return []
    return list(buf)


def _name(device: int) -> str:
    _, cf = _libs()
    ref = _get(device, "lnam", ctype=ctypes.c_void_p)
    if not ref or not ref[0]:
        return "?"
    buf = ctypes.create_string_buffer(512)
    cf.CFStringGetCString(ref[0], buf, 512, 0x08000100)  # UTF-8
    cf.CFRelease(ref[0])
    return buf.value.decode(errors="replace")


@dataclass
class OutputDevice:
    id: int
    name: str
    transport: int

    @property
    def is_builtin(self) -> bool:
        return self.transport == TRANSPORT_BUILTIN

    @property
    def is_airplay(self) -> bool:
        return self.transport == TRANSPORT_AIRPLAY


def _device(dev_id: int) -> OutputDevice:
    transport = _get(dev_id, "tran")
    return OutputDevice(dev_id, _name(dev_id), transport[0] if transport else 0)


def output_devices() -> list[OutputDevice]:
    return [_device(d) for d in _get(SYSTEM_OBJECT, "dev#") if _get(d, "stm#", SCOPE_OUTPUT)]


def current_output() -> OutputDevice | None:
    dev = _get(SYSTEM_OBJECT, "dOut")
    return _device(dev[0]) if dev else None


def describe(dev: OutputDevice | None, bridge_name: str = "") -> str:
    """Kurztext fürs Menü, z. B. „MacBook Pro-Lautsprecher“ oder „SONOS (AirPlay)“."""
    if dev is None:
        return "unbekannt"
    if dev.is_airplay and dev.name in ("AirPlay", "?") and bridge_name:
        return f"AirPlay ({bridge_name}?)"
    return dev.name


def open_sound_settings() -> None:
    r = subprocess.run(["open", SOUND_SETTINGS_URL], capture_output=True, text=True)
    if r.returncode != 0:
        raise ToolError("Die Ton-Einstellungen ließen sich nicht öffnen.",
                        "Von Hand: Systemeinstellungen → Ton → Ausgabe.")


def _set_default(dev: OutputDevice) -> None:
    ca, _ = _libs()
    value = ctypes.c_uint32(dev.id)
    for selector in ("dOut", "sOut"):  # Standardausgabe + Ausgabe für Systemtöne
        addr = _Address(_fourcc(selector), SCOPE_GLOBAL, 0)
        err = ca.AudioObjectSetPropertyData(SYSTEM_OBJECT, ctypes.byref(addr), 0, None,
                                            ctypes.sizeof(value), ctypes.byref(value))
        if err and selector == "dOut":
            raise ToolError(f"Umschalten auf „{dev.name}“ fehlgeschlagen (CoreAudio-Fehler {err}).")


def switch_to_builtin() -> OutputDevice:
    """Stellt Ausgabe und Systemtöne auf die eingebauten Lautsprecher."""
    builtin = next((d for d in output_devices() if d.is_builtin), None)
    if builtin is None:
        raise ToolError("Keine eingebauten Lautsprecher gefunden (Mac ohne Lautsprecher?).",
                        "Ausgabe von Hand wählen: Systemeinstellungen → Ton → Ausgabe.")
    _set_default(builtin)
    return builtin
