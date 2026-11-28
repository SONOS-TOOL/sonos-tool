/* Nachbau des Menüleisten-Fensters (src/sonos_tool/popover_ui.py) für die Webseite.
 * Maße, Texte und Verhalten wie im Programm; Daten kommen vom Beispiel-Lautsprecher
 * (demo/store.js), den sich das Fenster mit der iPhone-Vorschau teilt. */
(function () {
  var D = window.SonosDemo;
  if (!D) return;
  var $ = function (id) { return document.getElementById(id); };

  // wie EQ_PRESETS in src/sonos_tool/speaker.py
  var PRESETS = { neutral: [0, 0], rock: [4, 3], pop: [2, 3], hiphop: [6, 1], elektronisch: [5, 4],
    jazz: [1, 3], klassik: [0, 2], akustik: [1, 1], sprache: [-3, 3], bassboost: [8, 0] };
  var ICON_PLAY = '<svg viewBox="0 0 22 24" fill="currentColor"><path d="M4 2.6v18.8c0 1 1 1.6 1.9 1.1l15-9.4c.8-.5.8-1.7 0-2.2l-15-9.4C5 1 4 1.6 4 2.6z"/></svg>';
  var ICON_PAUSE = '<svg viewBox="0 0 22 24" fill="currentColor"><rect x="3" y="2" width="5.6" height="20" rx="1.6"/><rect x="13.4" y="2" width="5.6" height="20" rx="1.6"/></svg>';
  var ICON_SPEAKER = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 2h10a2.5 2.5 0 0 1 2.5 2.5v15A2.5 2.5 0 0 1 17 22H7a2.5 2.5 0 0 1-2.5-2.5v-15A2.5 2.5 0 0 1 7 2zm5 3.2a1.6 1.6 0 1 0 0 3.2 1.6 1.6 0 0 0 0-3.2zm0 5.3a4.4 4.4 0 1 0 0 8.8 4.4 4.4 0 0 0 0-8.8z"/></svg>';

  var mac = $("mac"), pop = $("pop"), arrow = $("pop-arrow"), icon = $("mb-icon"), more = $("mac-more"), note = $("demo-note");
  var vol = $("p-vol"), bass = $("p-bass"), treble = $("p-treble"), preset = $("p-preset");
  var bgs = [$("g0"), $("g1")], front = 0, coverKey, dragging = null, animating = false, open = true, macBusy = false;
  var defaultNote = note.innerHTML;

  Array.prototype.forEach.call(document.querySelectorAll(".pop .ticks"), function (t) {
    t.innerHTML = new Array(22).join("<i></i>");
  });

  function signed(v) { return v > 0 ? "+" + v : String(v); }
  function fill(r) { r.style.setProperty("--f", (r.value - r.min) / (r.max - r.min)); }
  function rgba(hex, a) {
    var n = parseInt(hex.slice(1), 16);
    return "rgba(" + (n >> 16) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }
  function presetFor(b, t) {
    for (var k in PRESETS) if (PRESETS[k][0] === b && PRESETS[k][1] === t) return k;
    return "custom";
  }
  function say(html) { note.innerHTML = html; }

  // Hintergrund: Verlauf aus den Cover-Farben, weich überblendet (0,6 s) wie im Programm
  function gradient(colors) {
    var old = bgs[front], next = bgs[1 - front];
    if (colors) {
      next.style.background = "linear-gradient(130deg," + rgba(colors[0], .55) + "," + rgba(colors[1], .36) + "," + rgba(colors[2], .18) + ")";
      next.style.opacity = 1; old.style.opacity = 0; front = 1 - front;
    } else {
      old.style.opacity = 0; next.style.opacity = 0;
    }
  }

  function render(v) {
    $("p-dot").className = "dot" + (v.playing ? " on" : "");
    $("p-head").textContent = v.name + " · " + (v.stopped ? "gestoppt" : v.playing ? "spielt" : "pausiert");
    $("p-power").setAttribute("aria-checked", String(v.bridge));
    $("mb-img").src = v.bridge ? "img/menubar-on.png" : "img/menubar-off.png";

    var key = v.cover || "none";
    if (key !== coverKey) {
      coverKey = key;
      $("p-cover").innerHTML = v.cover ? '<img alt="" src="' + v.cover + '">' : ICON_SPEAKER;
      gradient(v.colors);
    }
    $("p-title").textContent = v.title || (v.playing ? "Unbekannter Titel" : "Nichts wird gespielt");
    $("p-artist").textContent = v.artist || " ";
    $("p-source").textContent = v.source;
    $("p-play").innerHTML = v.playing ? ICON_PAUSE : ICON_PLAY;
    $("p-play").setAttribute("aria-label", v.playing ? "Pause" : "Abspielen");
    $("p-prev").disabled = $("p-next").disabled = !v.canSkip;

    if (dragging !== vol) { vol.value = v.volume; fill(vol); }
    $("p-vol-v").textContent = v.muted ? "stumm" : v.volume;

    if (!animating) {
      if (dragging !== bass) { bass.value = v.bass; fill(bass); }
      if (dragging !== treble) { treble.value = v.treble; fill(treble); }
      $("p-bass-v").textContent = signed(v.bass);
      $("p-treble-v").textContent = signed(v.treble);
      preset.value = presetFor(v.bass, v.treble);
    }
    $("p-loud").setAttribute("aria-checked", String(v.loudness));

    var btn = $("p-macbtn");
    if (v.macOnSonos) {
      $("p-mac").textContent = v.name + " (AirPlay)";
      btn.textContent = "Zum MacBook"; btn.disabled = false; btn.title = "";
    } else {
      $("p-mac").textContent = "MacBook Pro";
      btn.textContent = "Auf Play:1 …"; btn.disabled = !v.bridge || macBusy;
      btn.title = v.bridge ? "" : "Erst die AirPlay-Brücke einschalten";
    }
  }

  // --- Öffnen / Schließen wie NSPopover (Klick daneben schließt) -----------------
  function setOpen(on) {
    open = on;
    pop.classList.toggle("closed", !on);
    arrow.classList.toggle("closed", !on);
    icon.setAttribute("aria-expanded", String(on));
    $("mac-hint").classList.toggle("show", !on && !icon.hidden);
    more.hidden = true;
    if (on) {
      // Programm: sofort aufzoomen, kurz Platzhalter, dann Titel und Cover weich einblenden
      $("p-texts").style.opacity = 0; $("p-skel").className = "skel on";
      setTimeout(function () { $("p-skel").className = "skel"; $("p-texts").style.opacity = 1; }, 220);
    }
  }
  icon.addEventListener("click", function (e) { e.stopPropagation(); setOpen(!open); });
  mac.addEventListener("click", function (e) {
    if (!more.hidden && !more.contains(e.target)) { more.hidden = true; return; }
    if (open && !pop.contains(e.target) && !more.contains(e.target)) setOpen(false);
  });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape" && open) setOpen(false); });

  // --- Wiedergabe -----------------------------------------------------------------
  $("p-play").addEventListener("click", function () { D.api("toggle", {}, "menubar"); });
  $("p-prev").addEventListener("click", function () { D.api("prev", {}, "menubar"); });
  $("p-next").addEventListener("click", function () { D.api("next", {}, "menubar"); });

  function bindRange(r, apply) {
    r.addEventListener("input", function () { dragging = r; fill(r); apply(Number(r.value)); });
    r.addEventListener("change", function () { dragging = null; render(D.get()); });
  }
  bindRange(vol, function (v) { D.set({ volume: v, muted: false }, "menubar"); });
  bindRange(bass, function (v) { D.set({ bass: v }, "menubar"); });
  bindRange(treble, function (v) { D.set({ treble: v }, "menubar"); });

  // Preset: Regler gleiten in 0,3 s auf die Werte
  preset.addEventListener("change", function () {
    var target = PRESETS[preset.value];
    if (!target) return;
    var from = [Number(bass.value), Number(treble.value)], t0 = performance.now();
    animating = true;
    (function frame(now) {
      var k = Math.min(1, (now - t0) / 300), e = 1 - Math.pow(1 - k, 3);
      bass.value = from[0] + (target[0] - from[0]) * e; treble.value = from[1] + (target[1] - from[1]) * e;
      fill(bass); fill(treble);
      if (k < 1) return requestAnimationFrame(frame);
      animating = false;
      D.set({ bass: target[0], treble: target[1] }, "menubar");
    })(t0);
    $("p-bass-v").textContent = signed(target[0]);
    $("p-treble-v").textContent = signed(target[1]);
  });

  $("p-loud").addEventListener("click", function () { D.set({ loudness: !D.get().loudness }, "menubar"); });

  $("p-power").addEventListener("click", function () {
    var on = !D.get().bridge;
    D.set(on ? { bridge: true } : { bridge: false, macOnSonos: false }, "menubar");
    say(on ? "<b>Brücke an:</b> „" + D.get().name + " (AirPlay)“ ist auf iPhone und Mac wieder da. Das Symbol ist gefüllt."
           : "<b>Brücke aus:</b> Der Lautsprecher verschwindet aus der AirPlay-Liste, laufende AirPlay-Musik stoppt. Das Symbol zeigt nur noch den Umriss. Spotify Connect geht weiter.");
  });

  $("p-macbtn").addEventListener("click", function () {
    var v = D.get();
    if (v.macOnSonos) {
      D.set({ macOnSonos: false }, "menubar");
      say("<b>Zum MacBook:</b> Der Mac-Ton springt sofort zurück auf die eingebauten Lautsprecher.");
      return;
    }
    macBusy = true; render(v);
    say("<b>Auf Play:1 …</b> öffnet die Ton-Einstellungen von macOS. Dort „" + v.name + " (AirPlay)“ anklicken, fertig.");
    setTimeout(function () { macBusy = false; D.set({ macOnSonos: true }, "menubar"); }, 1400);
  });

  // --- Fußzeile -------------------------------------------------------------------
  var FOOT = {
    web: function () { say("<b>iPhone-Oberfläche:</b> öffnet die Fernbedienung im Browser. Hier unten kannst du sie ausprobieren."); var t = $("ausprobieren"); if (t) t.scrollIntoView({ behavior: "smooth", block: "start" }); },
    tv: function () { say("<b>Kopiert:</b> http://192.168.178.37:8080/tv – diese Adresse im Silk-Browser des Fire TV öffnen."); },
    logs: function () { say("<b>Logs:</b> öffnet die Protokolle von Brücke und Web-Oberfläche, praktisch bei der Fehlersuche."); },
    more: function (btn) {
      var r = btn.getBoundingClientRect(), m = mac.getBoundingClientRect();
      more.style.left = Math.max(8, r.right - m.left - 160) + "px";
      more.style.top = (r.bottom - m.top + 4) + "px";
      more.hidden = !more.hidden;
    }
  };
  Array.prototype.forEach.call(document.querySelectorAll(".pop .foot"), function (b) {
    b.addEventListener("click", function (e) { e.stopPropagation(); FOOT[b.dataset.foot](b); });
  });
  $("more-hide").addEventListener("click", function (e) {
    e.stopPropagation();
    setOpen(false); icon.hidden = true; $("mac-hint").classList.remove("show");
    say('<b>Symbol ausgeblendet</b> bis zum nächsten Login. <button type="button" id="restore" class="btn-ghost" style="border:0;background:none;color:var(--accent);font:inherit;cursor:pointer;text-decoration:underline">Wieder zeigen</button>');
    $("restore").addEventListener("click", function () { icon.hidden = false; setOpen(true); say(defaultNote); });
  });

  D.on(function (v, origin) { render(v); });
  render(D.get());
  $("p-texts").style.opacity = 1;
})();
