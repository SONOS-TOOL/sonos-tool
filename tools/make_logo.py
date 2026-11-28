#!/usr/bin/env python3
"""Logo und Profilbild aus dem Menüleisten-Lautsprecher (gleiche Maße wie tools/make_icons.py).

Aufruf:  python3 tools/make_logo.py
Ergebnis in branding/:
  logo.svg / logo-schwarz-2048.png / logo-weiss-2048.png   nur der Lautsprecher, transparent
  profilbild.svg / profilbild-2048.png                     Lautsprecher auf blauem Grund mit Schallwellen
  profilbild-dunkel.svg / profilbild-dunkel-2048.png       dasselbe auf dunklem Grund
und site/img/logo.svg für die Webseite.

PNG-Export über macOS (AppKit rendert SVG); auf anderen Systemen entstehen nur die SVGs.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "branding"

# Maße im Einheitsquadrat – identisch mit BOX/TWEETER/WOOFER in make_icons.py
BOX = (0.20, 0.04, 0.80, 0.96, 0.14)
TWEETER = (0.50, 0.27, 0.085)
WOOFER = (0.50, 0.64, 0.195)
DOME = 0.065


def f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def speaker_path(ox: float, oy: float, s: float) -> str:
    """Box mit ausgespartem Hochtöner und Tieftöner-Ring (Kalotte bleibt) – fill-rule evenodd."""
    x0, y0, x1, y1, r = (ox + BOX[0] * s, oy + BOX[1] * s, ox + BOX[2] * s, oy + BOX[3] * s, BOX[4] * s)
    box = (f"M{f(x0 + r)} {f(y0)}H{f(x1 - r)}A{f(r)} {f(r)} 0 0 1 {f(x1)} {f(y0 + r)}"
           f"V{f(y1 - r)}A{f(r)} {f(r)} 0 0 1 {f(x1 - r)} {f(y1)}H{f(x0 + r)}"
           f"A{f(r)} {f(r)} 0 0 1 {f(x0)} {f(y1 - r)}V{f(y0 + r)}A{f(r)} {f(r)} 0 0 1 {f(x0 + r)} {f(y0)}Z")

    def circle(cx, cy, rr):
        cx, cy, rr = ox + cx * s, oy + cy * s, rr * s
        return f"M{f(cx - rr)} {f(cy)}a{f(rr)} {f(rr)} 0 1 0 {f(2 * rr)} 0a{f(rr)} {f(rr)} 0 1 0 {f(-2 * rr)} 0Z"

    return box + circle(*TWEETER) + circle(*WOOFER) + circle(WOOFER[0], WOOFER[1], DOME)


def logo_svg(color: str = "#121A24") -> str:
    # Box füllt die Höhe; Breite nach Seitenverhältnis (0,6 × 0,92 der Einheit)
    s = 1024
    path = speaker_path(-0.20 * s + 32, -0.04 * s + 32, s)
    w, h = 0.60 * s + 64, 0.92 * s + 64
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {f(w)} {f(h)}" width="{f(w)}" height="{f(h)}">'
            f'<path fill="{color}" fill-rule="evenodd" d="{path}"/></svg>\n')


def profile_svg(bg: tuple[str, str], fg: str, ring: str) -> str:
    """1024 × 1024, Motiv mittig, damit es auch im runden Ausschnitt passt."""
    size = 1024
    s = 600 / 0.92                         # Box 600 px hoch
    ox = size / 2 - 0.5 * s
    oy = size / 2 - 0.5 * s - 6             # optische Mitte minimal höher
    wx, wy = size / 2, size / 2             # Kreise und Lichtschein in der Bildmitte
    rings = "".join(
        f'<circle cx="{f(wx)}" cy="{f(wy)}" r="{r}" fill="none" stroke="{ring}" stroke-opacity="{o}" stroke-width="{sw}"/>'
        for r, o, sw in ((390, .16, 4), (460, .11, 4), (530, .075, 4), (600, .05, 4), (670, .03, 4)))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}">
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{bg[0]}"/><stop offset="1" stop-color="{bg[1]}"/></linearGradient>
<radialGradient id="glow" cx="{f(wx / size)}" cy="{f(wy / size)}" r=".55"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".16"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></radialGradient>
</defs>
<rect width="{size}" height="{size}" fill="url(#bg)"/>
<rect width="{size}" height="{size}" fill="url(#glow)"/>
{rings}
<path fill="{fg}" fill-rule="evenodd" d="{speaker_path(ox, oy, s)}"/>
</svg>
'''


def render_png(svg_path: Path, png_path: Path, size: int) -> bool:
    """SVG als PNG speichern; die längere Seite wird `size` Pixel lang."""
    try:
        import AppKit  # noqa: F401  (pyobjc, nur macOS)
        from AppKit import (NSBitmapImageRep, NSCalibratedRGBColorSpace, NSCompositingOperationSourceOver,
                            NSGraphicsContext, NSImage, NSBitmapImageFileTypePNG)
        from Foundation import NSMakeRect, NSZeroRect
    except ImportError:
        return False
    img = NSImage.alloc().initWithContentsOfFile_(str(svg_path))
    if img is None:
        return False
    w0, h0 = img.size().width, img.size().height
    w, h = (size, round(size * h0 / w0)) if w0 >= h0 else (round(size * w0 / h0), size)
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, w, h, 8, 4, True, False, NSCalibratedRGBColorSpace, 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    img.drawInRect_fromRect_operation_fraction_(NSMakeRect(0, 0, w, h), NSZeroRect, NSCompositingOperationSourceOver, 1.0)
    NSGraphicsContext.restoreGraphicsState()
    rep.representationUsingType_properties_(NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(png_path), True)
    return True


def main() -> None:
    OUT.mkdir(exist_ok=True)
    files = {
        "logo.svg": logo_svg("#121A24"),
        "logo-weiss.svg": logo_svg("#FFFFFF"),
        "profilbild.svg": profile_svg(("#2F6BFF", "#1238B8"), "#F7F9FC", "#FFFFFF"),
        "profilbild-dunkel.svg": profile_svg(("#1B2433", "#0B1017"), "#F2F4F7", "#7097FF"),
    }
    for name, svg in files.items():
        (OUT / name).write_text(svg, encoding="utf-8")
    (ROOT / "site" / "img").mkdir(parents=True, exist_ok=True)
    (ROOT / "site" / "img" / "logo.svg").write_text(files["logo.svg"], encoding="utf-8")
    (ROOT / "site" / "img" / "profilbild.svg").write_text(files["profilbild.svg"], encoding="utf-8")   # Kopf + Browser-Symbol

    pngs = [("logo.svg", "logo-schwarz-2048.png", 2048), ("logo-weiss.svg", "logo-weiss-2048.png", 2048),
            ("profilbild.svg", "profilbild-2048.png", 2048), ("profilbild-dunkel.svg", "profilbild-dunkel-2048.png", 2048),
            ("profilbild.svg", "../site/img/apple-touch-icon.png", 180)]          # Symbol für „Zum Home-Bildschirm“
    done = [png for svg, png, w in pngs if render_png(OUT / svg, OUT / png, w)]
    print("SVG:", ", ".join(files))
    print("PNG:", ", ".join(done) if done else "– (nur unter macOS mit pyobjc)")


if __name__ == "__main__":
    main()
