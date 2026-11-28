"""Gemeinsame AppKit-Hilfen für das Menüleisten-Fenster (über PyObjC).

  Actions    – verbindet Knöpfe/Regler mit Python-Funktionen (per Tag)
  symbol     – SF Symbols als Bild
  _label, _fill_box, _flipped_view_class – kleine Bausteine
  render_png – Ansicht als Bild speichern (Vorschau/Tests)

AppKit wird erst beim ersten Aufruf geladen, damit der Rest des Tools (CLI, Tests
unter Linux) ohne PyObjC funktioniert.
"""

from __future__ import annotations

from typing import Callable


_classes: dict = {}


def _appkit():
    import AppKit
    import Foundation
    return AppKit, Foundation


# ---------------------------------------------------------------------------
# Hilfsklassen (werden einmal pro Prozess angelegt)
# ---------------------------------------------------------------------------

def _flipped_view_class():
    """NSView mit Ursprung oben links – Layout lässt sich dann von oben nach unten schreiben."""
    if "flipped" not in _classes:
        AppKit, _ = _appkit()

        class SonosFlippedView(AppKit.NSView):
            def isFlipped(self):
                return True

        _classes["flipped"] = SonosFlippedView
    return _classes["flipped"]


def _target_class():
    """Ziel für Klicks/Schieberegler: leitet an Python-Funktionen weiter (per Tag)."""
    if "target" not in _classes:
        _, Foundation = _appkit()

        class SonosActionTarget(Foundation.NSObject):
            def performAction_(self, sender):
                handler = self.handlers.get(sender.tag())
                if handler:
                    handler(sender)

        _classes["target"] = SonosActionTarget
    return _classes["target"]


class Actions:
    """Verbindet AppKit-Steuerelemente mit Python-Funktionen."""

    def __init__(self):
        self.target = _target_class().alloc().init()
        self.target.handlers = {}
        self._next = 1

    def bind(self, control, handler: Callable):
        tag = self._next
        self._next += 1
        control.setTag_(tag)
        control.setTarget_(self.target)
        control.setAction_("performAction:")
        self.target.handlers[tag] = handler
        return control


# ---------------------------------------------------------------------------
# Kleine Bausteine
# ---------------------------------------------------------------------------

def symbol(name: str, size: float = 15, weight: str = "regular", fallback: str = ""):
    """SF-Symbol als NSImage (Template, färbt sich passend ein)."""
    AppKit, _ = _appkit()
    img = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, fallback or name)
    if img is None:
        return None
    weights = {"regular": AppKit.NSFontWeightRegular, "medium": AppKit.NSFontWeightMedium,
               "semibold": AppKit.NSFontWeightSemibold, "bold": AppKit.NSFontWeightBold}
    config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, weights[weight])
    return img.imageWithSymbolConfiguration_(config)


def _label(text: str, size: float, weight=None, color=None, frame=None):
    AppKit, Foundation = _appkit()
    field = AppKit.NSTextField.labelWithString_(text)
    field.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight if weight is not None else AppKit.NSFontWeightRegular))
    field.setTextColor_(color or AppKit.NSColor.labelColor())
    field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
    field.cell().setTruncatesLastVisibleLine_(True)
    if frame:
        field.setFrame_(Foundation.NSMakeRect(*frame))
    return field


def _fill_box(frame, radius: float, color):
    """Gefüllte Fläche mit runden Ecken. NSBox färbt sich bei Hell/Dunkel-Wechsel selbst
    neu ein (anders als Layer-Farben, die beim Erstellen festgeschrieben werden)."""
    AppKit, Foundation = _appkit()
    box = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(*frame))
    box.setBoxType_(AppKit.NSBoxCustom)
    box.setBorderWidth_(0)
    box.setCornerRadius_(radius)
    box.setTitlePosition_(AppKit.NSNoTitle)
    box.setContentViewMargins_(Foundation.NSMakeSize(0, 0))
    box.setFillColor_(color)
    return box


def render_png(view, path: str) -> None:
    """Ansicht als PNG speichern (für Vorschau/Tests, ohne Bildschirm)."""
    AppKit, _ = _appkit()
    rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
    view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
    data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
    data.writeToFile_atomically_(path, True)
