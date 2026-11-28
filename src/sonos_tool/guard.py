"""Rauschschutz für den schnellen Modus (WAV + stream_type "track").

Problem (beobachtet am 27.11.2026): Nach einem kurzen Verbindungsabriss setzt der
Play:1 den Stream an einer Byte-Position fort, z. B.

    Content-Range: bytes 46278955-48376108/*

AirConnect liefert dann einfach live weiter. Ist die Position nicht durch 4 teilbar
(4 Byte = ein Stereo-Abtastwert bei 16 Bit), liest der Play:1 jeden Wert verschoben
→ lautes, übersteuertes Rauschen.

Gegenmaßnahme (mit Stille getestet): Der Play:1 puffert nach der Anfrage noch ca.
0,7 s. In dieser Zeit:
  1. stumm schalten,
  2. dieselbe Stream-Adresse samt AirConnects Beschreibung neu setzen → der Play:1
     ruft den Stream sauber von vorn ab (kein „gestoppt“, das iPhone pausiert nicht),
  3. sobald er wieder spielt, Stummschaltung aufheben (nur wenn sie von uns kam).
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable

RANGE = re.compile(r"Content-Range:\s*bytes\s+(\d+)-")
FRAME_BYTES = 4          # 16 Bit × 2 Kanäle
WAV_HEADER = 44          # durch 4 teilbar – ändert nichts an der Rechnung


def misaligned_offset(line: str) -> int | None:
    """Gibt den Offset zurück, wenn die Zeile ein schiefes Fortsetzen anzeigt, sonst None."""
    m = RANGE.search(line)
    if not m:
        return None
    offset = int(m.group(1))
    if offset <= WAV_HEADER:
        return None
    return offset if (offset - WAV_HEADER) % FRAME_BYTES else None


class Guard:
    """Beobachtet Log-Zeilen der Brücke und rettet den Stream bei schiefem Fortsetzen."""

    def __init__(self, get_device: Callable, log: Callable[[str], None], enabled: bool = True):
        self.get_device = get_device      # liefert ein soco.SoCo-Objekt (oder wirft)
        self.log = log
        self.enabled = enabled
        self._busy = threading.Lock()
        self.rescues = 0

    def feed(self, line: str) -> bool:
        """Eine Log-Zeile prüfen. True, wenn eine Rettung gestartet wurde."""
        if not self.enabled:
            return False
        offset = misaligned_offset(line)
        if offset is None:
            return False
        if not self._busy.acquire(blocking=False):
            return False                  # Rettung läuft schon
        threading.Thread(target=self._rescue, args=(offset,), daemon=True).start()
        return True

    def _rescue(self, offset: int) -> None:
        t0 = time.time()
        muted_by_us = False
        try:
            self.log(f"Schiefes Fortsetzen erkannt (Byte {offset}) – stumm, Stream sauber neu abrufen …")
            dev = self.get_device()
            if not dev.mute:
                dev.mute = True
                muted_by_us = True
            info = dev.avTransport.GetMediaInfo([("InstanceID", 0)])
            uri, meta = info.get("CurrentURI", ""), info.get("CurrentURIMetaData", "")
            if not uri:
                self.log("Keine Stream-Adresse mehr (Wiedergabe schon beendet) – nichts zu retten.")
            else:
                # Dieselbe Adresse + AirConnects Beschreibung → sauberer Neuabruf von vorn,
                # ohne „gestoppt“ (sonst pausiert die Brücke ggf. das iPhone).
                dev.avTransport.SetAVTransportURI([("InstanceID", 0), ("CurrentURI", uri),
                                                   ("CurrentURIMetaData", meta)])
                dev.play()
                playing = self._wait_playing(dev, 8.0)
                time.sleep(0.3)           # erste Daten sicher sauber
                self.log(f"Stream neu abgerufen ({'spielt wieder' if playing else 'spielt noch nicht'}) "
                         f"nach {time.time() - t0:.1f} s")
            if muted_by_us:
                dev.mute = False
            self.rescues += 1
        except Exception as exc:  # noqa: BLE001 - Schutz darf die Brücke nie stören
            # Bewusst NICHT wieder laut schalten: sonst käme womöglich das Rauschen.
            self.log(f"Rettung fehlgeschlagen ({exc}). Lautsprecher bleibt stumm – "
                     "Wiedergabe am iPhone/Mac neu starten und dann `sonos unmute`.")
        finally:
            self._busy.release()

    @staticmethod
    def _wait_playing(dev, limit: float) -> bool:
        end = time.time() + limit
        while time.time() < end:
            try:
                if dev.get_current_transport_info().get("current_transport_state") == "PLAYING":
                    return True
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.15)
        return False
