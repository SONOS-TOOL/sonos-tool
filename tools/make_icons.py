"""Erzeugt die App-Icons (PNG) ohne Zusatzbibliotheken.

Aufruf:  python3 tools/make_icons.py
Motiv: stilisierter Play:1 (abgerundeter Lautsprecher mit Gitter) auf dunklem Grund.
"""

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "src" / "sonos_tool" / "static"

BG = (18, 18, 18)
BODY = (242, 239, 233)
GRILLE = (60, 58, 55)
ACCENT = (92, 196, 138)


def rounded_rect(x, y, x0, y0, x1, y1, r):
    """Abstand (negativ = innen) zu einem abgerundeten Rechteck."""
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return math.hypot(x - cx, y - cy) - r


def pixel(u, v):
    """u, v in 0..1 → RGB. Mit einfacher Kantenglättung über die Distanz."""
    d = rounded_rect(u, v, 0.30, 0.16, 0.70, 0.84, 0.09)
    color = BG
    if d < 0.004:
        a = min(1.0, max(0.0, (0.004 - d) / 0.008))
        color = mix(BG, BODY, a)
        # Lautsprechergitter: Punkte im oberen Bereich
        if 0.24 < v < 0.62 and 0.36 < u < 0.64:
            gx = (u - 0.36) / 0.28 * 6
            gy = (v - 0.24) / 0.38 * 8
            dist = math.hypot(gx - round(gx - 0.5) - 0.5, gy - round(gy - 0.5) - 0.5)
            if dist < 0.30:
                color = mix(color, GRILLE, min(1.0, (0.30 - dist) / 0.08))
        # Statuslicht unten
        led = math.hypot(u - 0.5, v - 0.74) - 0.022
        if led < 0:
            color = mix(color, ACCENT, min(1.0, -led / 0.006))
    return color


def mix(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def png(size: int) -> bytes:
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            row.extend(pixel((x + 0.5) / size, (y + 0.5) / size))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


if __name__ == "__main__":
    for name, size in (("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512)):
        (OUT / name).write_bytes(png(size))
        print("geschrieben:", OUT / name)


# ---------------------------------------------------------------------------
# Menüleisten-Symbole (Template: schwarz + Transparenz, macOS färbt selbst ein)
# Motiv: Lautsprecher-Box mit Hochtöner (oben) und Tieftöner (unten)
# ---------------------------------------------------------------------------

BOX = (0.20, 0.04, 0.80, 0.96, 0.14)   # x0, y0, x1, y1, Eckenradius
TWEETER = (0.50, 0.27, 0.085)          # cx, cy, r
WOOFER = (0.50, 0.64, 0.195)


def _in_box(x, y, inset=0.0):
    x0, y0, x1, y1, r = BOX
    return rounded_rect(x, y, x0 + inset, y0 + inset, x1 - inset, y1 - inset, max(0.01, r - inset)) <= 0


def _dist(x, y, c):
    return math.hypot(x - c[0], y - c[1])


def menubar_on_shape(x, y):
    """An: gefüllte Box, Lautsprecher ausgespart (wie ein beleuchteter Lautsprecher)."""
    if not _in_box(x, y):
        return False
    if _dist(x, y, TWEETER) <= TWEETER[2]:
        return False                                   # Hochtöner als Loch
    d = _dist(x, y, WOOFER)
    if d <= WOOFER[2]:
        return d <= 0.065                              # Tieftöner: Ring frei, Mitte (Kalotte) gefüllt
    return True


def menubar_off_shape(x, y):
    """Aus: nur Umrisse."""
    w = 0.075
    if _in_box(x, y) and not _in_box(x, y, inset=w):
        return True                                    # Rahmen
    if abs(_dist(x, y, TWEETER) - TWEETER[2] + w / 4) <= w / 2:
        return True                                    # Hochtöner-Ring
    if abs(_dist(x, y, WOOFER) - WOOFER[2] + w / 4) <= w / 2:
        return True                                    # Tieftöner-Ring
    return _dist(x, y, WOOFER) <= 0.05                 # Kalotte


def png_rgba(size, shape, samples=4):
    rows = []
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            hits = 0
            for sy in range(samples):
                for sx in range(samples):
                    if shape((px + (sx + 0.5) / samples) / size, (py + (sy + 0.5) / samples) / size):
                        hits += 1
            row.extend((0, 0, 0, round(255 * hits / samples ** 2)))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


if __name__ == "__main__":
    for state in ("on", "off"):
        path = OUT / f"menubar-{state}.png"
        # 40 px = 20 pt auf Retina-Displays
        shape = menubar_on_shape if state == "on" else menubar_off_shape
        path.write_bytes(png_rgba(40, shape))
        print("geschrieben:", path)
