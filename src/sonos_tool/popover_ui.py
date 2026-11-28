"""Fenster (Popover) unter dem Menüleisten-Symbol – im Stil des Kontrollzentrums.

  ┌─────────────────────────────────────┐
  │ ● SONOS · spielt         AirPlay [━◯]│
  │ [Cover] Titel                        │  Platzhalter → weich einblenden
  │         Interpret                    │
  │         Quelle                       │
  │          ⏮      ⏯      ⏭             │
  │ 🔈 ━━━━━━━━●━━━━━━━━━━━━━━━━━   13  │
  │ ─────────────────────────────────── │
  │ Klang                                │
  │ Bass   ━━━━━━━━━━━━●━━━━━━━━━   +4  │
  │ Höhen  ━━━━━━━━━━━●━━━━━━━━━━   +1  │
  │ Loudness [━◯]          [Rock      ⌄]│  Preset-Auswahl
  │ ─────────────────────────────────── │
  │ Mac-Ton · MacBook  ⊚ [Auf Play:1 …]  │  ⊚ = Apples AirPlay-Auswahl
  │ ─────────────────────────────────── │
  │    📱       📺       📄       …       │
  └─────────────────────────────────────┘

* Hintergrund: Farbverlauf aus den Hauptfarben des Covers (gleitet bei Titelwechsel).
* Schalter und Regler monochrom (Schriftfarbe), passen zu jedem Cover.
* Alle Farben außer dem Cover-Verlauf sind System-Farben → hell/dunkel automatisch.
"""

from __future__ import annotations

from typing import Callable

from .menubar_views import Actions, _appkit, _fill_box, _flipped_view_class, _label, symbol

WIDTH = 320
PAD = 16
HEIGHT = 390

_classes: dict = {}


def _ca(name: str):
    import objc
    return objc.lookUpClass(name)


# ---------------------------------------------------------------------------
# Monochromer Schalter (NSSwitch lässt sich nicht einfärben)
# ---------------------------------------------------------------------------

def _toggle_class():
    if "toggle" not in _classes:
        import objc
        AppKit, Foundation = _appkit()

        class SonosToggle(AppKit.NSView):
            def initWithFrame_(self, frame):
                self = objc.super(SonosToggle, self).initWithFrame_(frame)
                if self is None:
                    return None
                self.on = False
                self.enabled = True
                self.callback = None
                return self

            def isFlipped(self):
                return True

            def acceptsFirstMouse_(self, event):
                return True

            def drawRect_(self, rect):
                b = self.bounds()
                h = b.size.height
                track = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(b, h / 2, h / 2)
                if self.on:
                    AppKit.NSColor.labelColor().colorWithAlphaComponent_(0.85 if self.enabled else 0.35).setFill()
                else:
                    AppKit.NSColor.tertiaryLabelColor().setFill()
                track.fill()
                knob_d = h - 4
                x = b.size.width - knob_d - 2 if self.on else 2
                knob = AppKit.NSBezierPath.bezierPathWithOvalInRect_(Foundation.NSMakeRect(x, 2, knob_d, knob_d))
                AppKit.NSColor.windowBackgroundColor().setFill()
                knob.fill()

            def mouseDown_(self, event):
                if not self.enabled:
                    return
                self.on = not self.on
                self.setNeedsDisplay_(True)
                if self.callback:
                    self.callback(self.on)

            def setOn_(self, value):
                self.on = bool(value)
                self.setNeedsDisplay_(True)

            def setEnabled_(self, value):
                self.enabled = bool(value)
                self.setNeedsDisplay_(True)

        _classes["toggle"] = SonosToggle
    return _classes["toggle"]


def _gradient_view_class():
    """Hintergrund mit diagonalem Farbverlauf (selbst gezeichnet, lässt sich überblenden)."""
    if "gradient" not in _classes:
        AppKit, _ = _appkit()

        class SonosGradientView(AppKit.NSView):
            def drawRect_(self, rect):
                colors = getattr(self, "colors", None)
                if colors:
                    grad = AppKit.NSGradient.alloc().initWithColors_(colors)
                    grad.drawInRect_angle_(self.bounds(), -40)

        _classes["gradient"] = SonosGradientView
    return _classes["gradient"]


# ---------------------------------------------------------------------------
# Farben aus dem Cover
# ---------------------------------------------------------------------------

def cover_colors(image, samples: int = 3) -> list[tuple[float, float, float]]:
    """Hauptfarben eines NSImage: Bild auf 3×3 Pixel verkleinern, drei markante Felder nehmen."""
    AppKit, Foundation = _appkit()
    rep = AppKit.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, samples, samples, 8, 4, True, False, AppKit.NSDeviceRGBColorSpace, 0, 0)
    ctx = AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(ctx)
    image.drawInRect_fromRect_operation_fraction_(Foundation.NSMakeRect(0, 0, samples, samples),
                                                  Foundation.NSZeroRect, AppKit.NSCompositingOperationCopy, 1.0)
    AppKit.NSGraphicsContext.restoreGraphicsState()
    picks = [(0, 0), (samples // 2, samples // 2), (samples - 1, samples - 1)]
    out = []
    for x, y in picks:
        c = rep.colorAtX_y_(x, y)
        if c is not None:
            c = c.colorUsingColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
            out.append((c.redComponent(), c.greenComponent(), c.blueComponent()))
    return _vivid(out)


def _vivid(colors: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Etwas kräftiger machen, damit der Verlauf nicht grau wirkt (nur Sättigung anheben)."""
    import colorsys
    result = []
    for r, g, b in colors:
        h, l, s = colorsys.rgb_to_hls(r, g, b)
        result.append(colorsys.hls_to_rgb(h, min(max(l, 0.25), 0.75), min(1.0, s * 1.35 + 0.05)))
    return result


# ---------------------------------------------------------------------------
# Das Fenster
# ---------------------------------------------------------------------------

class PopoverUI:
    COVER = 64

    def __init__(self, cb: dict[str, Callable]):
        """cb: Funktionen für prev, toggle, next, volume(v), eq(which, v), loudness(bool), preset(key),
        mac_to_sonos, mac_to_builtin, power(bool), open_web, copy_tv, logs, more(sender)."""
        AppKit, Foundation = _appkit()
        self.cb = cb
        self.actions = Actions()          # festhalten: Steuerelemente halten ihr Ziel nicht
        W, P = WIDTH, PAD
        self.view = _flipped_view_class().alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, W, HEIGHT))

        # --- Hintergrund: Farbverlauf aus dem Cover (zwei Ebenen zum Überblenden) ---
        self.bgs = []
        for _ in range(2):
            g = _gradient_view_class().alloc().initWithFrame_(Foundation.NSMakeRect(0, 0, W, HEIGHT))
            g.colors = None
            g.setAlphaValue_(0.0)
            g.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
            self.view.addSubview_(g)
            self.bgs.append(g)
        self._bg_front = 0

        # --- Kopfzeile -------------------------------------------------------
        self.dot = _fill_box((P, 19, 7, 7), 3.5, AppKit.NSColor.tertiaryLabelColor())
        self.header = _label("Sonos", 13, AppKit.NSFontWeightSemibold, frame=(P + 13, 13, 190, 18))
        airplay = _label("AirPlay", 11, color=AppKit.NSColor.secondaryLabelColor(), frame=(W - P - 40 - 52, 15, 48, 15))
        airplay.setAlignment_(AppKit.NSTextAlignmentRight)
        self.toggle = _toggle_class().alloc().initWithFrame_(Foundation.NSMakeRect(W - P - 36, 12, 36, 20))
        self.toggle.callback = lambda on: self.cb["power"](on)
        for v in (self.dot, self.header, airplay, self.toggle):
            self.view.addSubview_(v)

        # --- Jetzt läuft -----------------------------------------------------
        C, cy = self.COVER, 44
        self.view.addSubview_(_fill_box((P, cy, C, C), 10, AppKit.NSColor.quaternaryLabelColor()))
        self.cover = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(P, cy, C, C))
        self.cover.setWantsLayer_(True)
        self.cover.layer().setCornerRadius_(10)
        self.cover.layer().setMasksToBounds_(True)
        self.placeholder = symbol("hifispeaker.fill", 26)
        self.cover.setImage_(self.placeholder)
        self.cover.setImageScaling_(AppKit.NSImageScaleNone)
        self.cover.setContentTintColor_(AppKit.NSColor.secondaryLabelColor())
        self.view.addSubview_(self.cover)
        self._cover_key = None

        tx = P + C + 12
        tw = W - tx - P
        self.texts = _flipped_view_class().alloc().initWithFrame_(Foundation.NSMakeRect(tx, cy, tw, C))
        self.title = _label("", 14, AppKit.NSFontWeightSemibold, frame=(0, 3, tw, 19))
        self.artist = _label("", 12, color=AppKit.NSColor.secondaryLabelColor(), frame=(0, 23, tw, 16))
        self.source = _label("", 11, color=AppKit.NSColor.tertiaryLabelColor(), frame=(0, 42, tw, 15))
        for v in (self.title, self.artist, self.source):
            self.texts.addSubview_(v)
        self.texts.setAlphaValue_(0.0)
        self.view.addSubview_(self.texts)
        # Platzhalter-Balken (pulsieren, bis Daten da sind)
        self.skeleton = _flipped_view_class().alloc().initWithFrame_(Foundation.NSMakeRect(tx, cy, tw, C))
        for y, w in ((7, 0.82), (27, 0.55), (45, 0.65)):
            self.skeleton.addSubview_(_fill_box((0, y, tw * w, 10), 5, AppKit.NSColor.quaternaryLabelColor()))
        self.skeleton.setWantsLayer_(True)
        self.view.addSubview_(self.skeleton)

        # Transport
        cx, ty = W / 2, 118
        self.prev = self._icon_button("backward.fill", 17, (cx - 82, ty, 44, 34), "prev", "Zurück")
        self.play = self._icon_button("play.fill", 24, (cx - 24, ty - 3, 48, 40), "toggle", "Abspielen/Pause")
        self.next = self._icon_button("forward.fill", 17, (cx + 38, ty, 44, 34), "next", "Weiter")

        # Lautstärke
        vy = 160
        self._small_icon("speaker.fill", (P, vy + 3, 16, 16))
        self.volume = self._slider((P + 22, vy, W - 2 * P - 22 - 32, 22), 0, 100, self._on_volume)
        self.volume_label = self._value_label((W - P - 28, vy + 3, 28, 16))

        self._separator(194)

        # --- Klang -----------------------------------------------------------
        self.view.addSubview_(_label("Klang", 12, AppKit.NSFontWeightSemibold, frame=(P, 204, 100, 16)))
        self.eq_sliders, self.eq_labels = {}, {}
        for which, name, y in (("bass", "Bass", 226), ("treble", "Höhen", 252)):
            self.view.addSubview_(_label(name, 12, color=AppKit.NSColor.secondaryLabelColor(), frame=(P, y + 3, 44, 16)))
            s = self._slider((P + 48, y, W - 2 * P - 48 - 32, 22), -10, 10,
                             lambda sender, w=which: self._on_eq(w, sender))
            s.setNumberOfTickMarks_(21)
            s.setAllowsTickMarkValuesOnly_(True)
            self.eq_sliders[which] = s
            self.eq_labels[which] = self._value_label((W - P - 28, y + 3, 28, 16))
        # Loudness als monochromer Schalter (Häkchen wäre in der Systemakzentfarbe)
        self.view.addSubview_(_label("Loudness", 12, color=AppKit.NSColor.secondaryLabelColor(), frame=(P, 284, 70, 16)))
        self.loudness = _toggle_class().alloc().initWithFrame_(Foundation.NSMakeRect(P + 70, 282, 32, 18))
        self.loudness.callback = lambda on: self.cb["loudness"](on)
        self.view.addSubview_(self.loudness)
        # Presets: Auswahlfeld; „Benutzerdefiniert“ erscheint, sobald man selbst schiebt
        from .speaker import CUSTOM_PRESET, EQ_PRESETS
        self.preset = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(
            Foundation.NSMakeRect(W - P - 150, 279, 150, 24), False)
        self.preset.setControlSize_(AppKit.NSControlSizeSmall)
        self.preset.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        self.preset.setAutoenablesItems_(False)
        menu = self.preset.menu()
        for key, (name, _b, _t) in EQ_PRESETS.items():
            self.preset.addItemWithTitle_(name)
            self.preset.lastItem().setRepresentedObject_(key)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        self.preset.addItemWithTitle_(CUSTOM_PRESET)
        self._custom_item = self.preset.lastItem()          # nur Anzeige: Auswahl bewirkt nichts
        self.actions.bind(self.preset, self._on_preset)
        self.view.addSubview_(self.preset)

        self._separator(314)

        # --- Mac-Ton ---------------------------------------------------------
        self.view.addSubview_(_label("Mac-Ton", 12, AppKit.NSFontWeightSemibold, frame=(P, 328, 60, 16)))
        self.mac_label = _label("–", 12, color=AppKit.NSColor.secondaryLabelColor(), frame=(P + 60, 328, W - 2 * P - 60 - 116, 16))
        self.view.addSubview_(self.mac_label)
        self.mac_button = self._text_button("Auf Play:1", (W - P - 108, 324, 108, 24), "mac_to_sonos")
        self._mac_target = "mac_to_sonos"

        self._separator(358)

        # --- Fußzeile --------------------------------------------------------
        icons = (("iphone", "open_web", "iPhone-Oberfläche öffnen"), ("tv", "copy_tv", "Fire-TV-Adresse kopieren"),
                 ("doc.text.magnifyingglass", "logs", "Logs anzeigen"), ("ellipsis.circle", "more", "Mehr"))
        step = (W - 2 * P) / len(icons)
        self.footer = {}
        for i, (sym, key, tip) in enumerate(icons):
            x = P + step * i + step / 2 - 16
            self.footer[key] = self._icon_button(sym, 15, (x, 362, 32, 24), key, tip, secondary=True)

        self.show_loading()

    # --- kleine Bausteine -------------------------------------------------
    def _icon_button(self, name, size, frame, key, tip, secondary=False):
        AppKit, Foundation = _appkit()
        b = AppKit.NSButton.alloc().initWithFrame_(Foundation.NSMakeRect(*frame))
        b.setBordered_(False)
        b.setImage_(symbol(name, size))
        b.setImagePosition_(AppKit.NSImageOnly)
        b.setContentTintColor_(AppKit.NSColor.secondaryLabelColor() if secondary else AppKit.NSColor.labelColor())
        b.setToolTip_(tip)
        self.actions.bind(b, lambda sender, k=key: self.cb[k](sender) if k == "more" else self.cb[k]())
        self.view.addSubview_(b)
        return b

    def _text_button(self, title, frame, key):
        AppKit, Foundation = _appkit()
        b = AppKit.NSButton.buttonWithTitle_target_action_(title, None, None)
        b.setFrame_(Foundation.NSMakeRect(*frame))
        b.setControlSize_(AppKit.NSControlSizeSmall)
        b.setFont_(AppKit.NSFont.systemFontOfSize_(11))
        b.setBezelStyle_(AppKit.NSBezelStyleRounded)
        self.actions.bind(b, lambda sender: self.cb[self._button_key(sender, key)]())
        self.view.addSubview_(b)
        return b

    def _button_key(self, sender, default):
        return self._mac_target if sender is self.mac_button else default

    def _slider(self, frame, lo, hi, handler):
        AppKit, Foundation = _appkit()
        s = AppKit.NSSlider.sliderWithValue_minValue_maxValue_target_action_(0, lo, hi, None, None)
        s.setFrame_(Foundation.NSMakeRect(*frame))
        s.setContinuous_(True)
        s.setControlSize_(AppKit.NSControlSizeSmall)
        s.setTrackFillColor_(AppKit.NSColor.labelColor())        # monochrom
        self.actions.bind(s, handler)
        self.view.addSubview_(s)
        return s

    def _value_label(self, frame):
        AppKit, _ = _appkit()
        lab = _label("–", 12, AppKit.NSFontWeightMedium, frame=frame)
        lab.setAlignment_(AppKit.NSTextAlignmentRight)
        lab.setFont_(AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(12, AppKit.NSFontWeightMedium))
        self.view.addSubview_(lab)
        return lab

    def _small_icon(self, name, frame):
        AppKit, Foundation = _appkit()
        v = AppKit.NSImageView.alloc().initWithFrame_(Foundation.NSMakeRect(*frame))
        v.setImage_(symbol(name, 12))
        v.setContentTintColor_(AppKit.NSColor.secondaryLabelColor())
        self.view.addSubview_(v)

    def _separator(self, y):
        AppKit, Foundation = _appkit()
        box = AppKit.NSBox.alloc().initWithFrame_(Foundation.NSMakeRect(PAD, y, WIDTH - 2 * PAD, 1))
        box.setBoxType_(AppKit.NSBoxSeparator)
        self.view.addSubview_(box)

    # --- Regler-Ereignisse --------------------------------------------------
    def _on_volume(self, sender):
        v = int(sender.intValue())
        self.volume_label.setStringValue_(str(v))
        self.cb["volume"](v)

    def _on_eq(self, which, sender):
        v = int(round(sender.doubleValue()))
        sender.setIntValue_(v)
        self.eq_labels[which].setStringValue_(_signed(v))
        self._select_preset(None)                        # selbst verändert → benutzerdefiniert
        self.cb["eq"](which, v)

    def _on_preset(self, sender):
        from .speaker import EQ_PRESETS
        item = sender.selectedItem()
        key = item.representedObject() if item is not None else None
        if not key:
            return
        _name, bass, treble = EQ_PRESETS[key]
        self._move_sliders({"bass": bass, "treble": treble}, animate=True)
        self.cb["preset"](key)

    def _move_sliders(self, values: dict, animate: bool):
        AppKit, _ = _appkit()

        def run(ctx=None):
            if ctx is not None:
                ctx.setDuration_(0.3)
            for which, v in values.items():
                slider = self.eq_sliders[which]
                (slider.animator() if animate else slider).setDoubleValue_(float(v))
                self.eq_labels[which].setStringValue_(_signed(v))
        if animate:
            AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(run, None)
        else:
            run()

    def _select_preset(self, key):
        if key is None:
            self.preset.selectItem_(self._custom_item)
            return
        index = self.preset.indexOfItemWithRepresentedObject_(key)
        if index >= 0:
            self.preset.selectItemAtIndex_(index)

    # --- Anzeige ------------------------------------------------------------
    def show_loading(self):
        """Platzhalter zeigen (pulsieren), echte Texte ausblenden."""
        self.texts.setAlphaValue_(0.0)
        self.skeleton.setAlphaValue_(1.0)
        anim = _ca("CABasicAnimation").animationWithKeyPath_("opacity")
        anim.setFromValue_(1.0)
        anim.setToValue_(0.35)
        anim.setDuration_(0.6)
        anim.setAutoreverses_(True)
        anim.setRepeatCount_(1e9)
        self.skeleton.layer().addAnimation_forKey_(anim, "pulse")
        self._loading = True

    def _reveal(self):
        """Echte Inhalte weich einblenden (0,25 s)."""
        if not getattr(self, "_loading", False):
            return
        AppKit, _ = _appkit()
        self._loading = False
        self.skeleton.layer().removeAnimationForKey_("pulse")

        def animate(ctx):
            ctx.setDuration_(0.25)
            self.skeleton.animator().setAlphaValue_(0.0)
            self.texts.animator().setAlphaValue_(1.0)
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(animate, None)

    def show_status(self, st: dict, volume_max: int, hold_volume: bool):
        AppKit, _ = _appkit()
        playing = st["state"] in ("PLAYING", "TRANSITIONING")
        self.header.setStringValue_(f"{st['name']} · {st['state_label']}")
        self.dot.setFillColor_(AppKit.NSColor.labelColor() if playing else AppKit.NSColor.tertiaryLabelColor())
        self.title.setStringValue_(st.get("title") or ("Unbekannter Titel" if playing else "Nichts wird gespielt"))
        self.artist.setStringValue_(st.get("artist") or st.get("album") or " ")
        self.source.setStringValue_(st.get("source") or "")
        self.play.setImage_(symbol("pause.fill" if playing else "play.fill", 24))
        for b in (self.prev, self.next):
            b.setEnabled_(bool(st.get("can_skip")))
        for b in (self.play, self.volume):
            b.setEnabled_(True)
        self.volume.setMaxValue_(volume_max)
        if not hold_volume:
            self.volume.setIntValue_(st["volume"])
            self.volume_label.setStringValue_("stumm" if st.get("muted") else str(st["volume"]))
        self._reveal()

    def show_error(self, message: str, hint: str = ""):
        AppKit, _ = _appkit()
        self.header.setStringValue_("Sonos · nicht verbunden")
        self.dot.setFillColor_(AppKit.NSColor.systemOrangeColor())
        self.title.setStringValue_(message)
        self.artist.setStringValue_(hint or " ")
        self.source.setStringValue_("")
        for b in (self.prev, self.play, self.next, self.volume):
            b.setEnabled_(False)
        self.show_cover(None, None)
        self._reveal()

    def show_cover(self, key, data: bytes | None):
        """Cover setzen und Hintergrundfarben daraus ableiten (nur bei neuem Cover)."""
        AppKit, Foundation = _appkit()
        if key == self._cover_key and key is not None:
            return
        self._cover_key = key
        image = None
        if data:
            image = AppKit.NSImage.alloc().initWithData_(Foundation.NSData.dataWithBytes_length_(data, len(data)))
        if image is not None:
            self.cover.setImage_(image)
            self.cover.setImageScaling_(AppKit.NSImageScaleAxesIndependently)
            self._set_gradient(cover_colors(image))
        else:
            self.cover.setImage_(self.placeholder)
            self.cover.setImageScaling_(AppKit.NSImageScaleNone)
            self._set_gradient(None)

    def _set_gradient(self, colors, animate: bool = True):
        """Neuen Farbverlauf auf der hinteren Ebene zeichnen und weich darüber blenden."""
        AppKit, _ = _appkit()
        old = self.bgs[self._bg_front]
        new = self.bgs[1 - self._bg_front]
        if colors:
            alphas = (0.55, 0.36, 0.18)
            new.colors = [AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)
                          for (r, g, b), a in zip(colors, alphas)]
            new.setNeedsDisplay_(True)
            self._bg_front = 1 - self._bg_front
        targets = {new: 1.0 if colors else 0.0, old: 0.0}
        if not animate:
            for v, a in targets.items():
                v.setAlphaValue_(a)
            return

        def run(ctx):
            ctx.setDuration_(0.6)
            for v, a in targets.items():
                v.animator().setAlphaValue_(a)
        AppKit.NSAnimationContext.runAnimationGroup_completionHandler_(run, None)

    def show_eq(self, eq: dict | None, hold: bool):
        AppKit, _ = _appkit()
        enabled = eq is not None
        for s in self.eq_sliders.values():
            s.setEnabled_(enabled)
        self.loudness.setEnabled_(enabled)
        self.preset.setEnabled_(enabled)
        if not enabled:
            return
        self.loudness.setOn_(eq["loudness"])
        if hold:
            return
        from .speaker import preset_for
        self._move_sliders({"bass": eq["bass"], "treble": eq["treble"]}, animate=False)
        self._select_preset(preset_for(eq))

    def show_mac_audio(self, output_name: str, on_builtin: bool, bridge_on: bool):
        self.mac_label.setStringValue_(output_name.replace("-Lautsprecher", "").replace(" Lautsprecher", ""))
        if on_builtin:
            self.mac_button.setTitle_("Auf Play:1 …")
            self._mac_target = "mac_to_sonos"
            self.mac_button.setEnabled_(bridge_on)
            self.mac_button.setToolTip_("" if bridge_on else "Erst die AirPlay-Brücke einschalten")
        else:
            self.mac_button.setTitle_("Zum MacBook")
            self._mac_target = "mac_to_builtin"
            self.mac_button.setEnabled_(True)
            self.mac_button.setToolTip_("")

    def show_power(self, on: bool | None, busy: bool = False):
        self.toggle.setEnabled_(not busy)
        if on is not None:
            self.toggle.setOn_(on)

    def flash_footer(self, key: str, text: str):
        """Kurze Rückmeldung als Tooltip-Ersatz (z. B. „kopiert ✓“)."""
        self.footer[key].setToolTip_(text)


def popover_delegate(on_shown: Callable, on_closed: Callable):
    """NSPopover-Delegat: meldet, wann das Fenster offen bzw. wieder zu ist."""
    if "pdelegate" not in _classes:
        _, Foundation = _appkit()

        class SonosPopoverDelegate(Foundation.NSObject):
            def popoverDidShow_(self, notification):
                self.on_shown()

            def popoverDidClose_(self, notification):
                self.on_closed()

        _classes["pdelegate"] = SonosPopoverDelegate
    d = _classes["pdelegate"].alloc().init()
    d.on_shown = on_shown
    d.on_closed = on_closed
    return d


def _signed(v: int) -> str:
    return f"+{v}" if v > 0 else str(v)


def render_png(ui: PopoverUI, path: str) -> None:
    from .menubar_views import render_png as _render
    _render(ui.view, path)

