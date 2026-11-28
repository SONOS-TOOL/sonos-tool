/* Beispiel-Lautsprecher für die Vorschau auf der Webseite.
 *
 * Ein gemeinsamer Zustand für das nachgebaute Menüleisten-Fenster und die echte
 * iPhone-Oberfläche (demo/iphone.html). api() beantwortet dieselben Anfragen wie
 * der echte Web-Server (src/sonos_tool/web.py), nur ohne Lautsprecher.
 */
(function () {
  if (window.SonosDemo) return;

  var TRACKS = [
    { title: "Nachtfahrt", artist: "Kassettendeck", source: "AirPlay · vom iPhone", skip: true,
      colors: ["#E8743B", "#B23A6F", "#3B2A80"], shape: "sun" },
    { title: "Sonntag im Hof", artist: "Mira Lenz", source: "AirPlay · vom Mac", skip: true,
      colors: ["#2F9E8F", "#F2C14E", "#1F4E79"], shape: "rings" },
    { title: "Funkstille", artist: "Die Antennen", source: "Spotify Connect", skip: true,
      colors: ["#7BC67E", "#0F3D3E", "#D9ED92"], shape: "bars" },
    { title: "Morgenmagazin", artist: "Stadtradio", source: "Radio", skip: false,
      colors: ["#5B8DEF", "#F06C9B", "#26215C"], shape: "wave" }
  ];

  // wie EQ_PRESETS in src/sonos_tool/speaker.py
  var PRESETS = { neutral: [0, 0], rock: [4, 3], pop: [2, 3], hiphop: [6, 1], elektronisch: [5, 4],
    jazz: [1, 3], klassik: [0, 2], akustik: [1, 1], sprache: [-3, 3], bassboost: [8, 0] };

  var s = {
    name: "Wohnzimmer", model: "Play:1", ip: "192.168.178.40",
    track: 0, playing: true, volume: 13, muted: false,
    bass: 4, treble: 3, loudness: true,
    bridge: true, macOnSonos: false
  };
  var listeners = [];
  var covers = {};

  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, Math.round(v))); }

  function cover(i) {
    if (covers[i]) return covers[i];
    var t = TRACKS[i], c = t.colors, art = "";
    if (t.shape === "sun") art = '<circle cx="64" cy="70" r="30" fill="' + c[0] + '" opacity=".9"/><rect y="86" width="128" height="42" fill="' + c[2] + '" opacity=".85"/>';
    if (t.shape === "rings") art = '<circle cx="64" cy="64" r="44" fill="none" stroke="' + c[1] + '" stroke-width="10"/><circle cx="64" cy="64" r="22" fill="' + c[1] + '"/>';
    if (t.shape === "bars") art = [18, 40, 62, 84].map(function (x, k) { var h = [60, 92, 44, 76][k]; return '<rect x="' + x + '" y="' + (110 - h) + '" width="16" height="' + h + '" rx="8" fill="' + c[2] + '"/>'; }).join("");
    if (t.shape === "wave") art = '<path d="M0 78 Q32 46 64 78 T128 78 V128 H0Z" fill="' + c[1] + '" opacity=".9"/>';
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">' +
      '<stop offset="0" stop-color="' + c[0] + '"/><stop offset="1" stop-color="' + c[2] + '"/></linearGradient></defs>' +
      '<rect width="128" height="128" fill="url(#g)"/>' + art + '</svg>';
    covers[i] = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
    return covers[i];
  }

  function airplayCut() {
    // Brücke aus → AirPlay-Wiedergabe bricht ab (wie in echt)
    return !s.bridge && TRACKS[s.track].source.indexOf("AirPlay") === 0;
  }

  function snapshot() {
    var t = TRACKS[s.track], stopped = airplayCut();
    return {
      name: s.name, model: s.model, ip: s.ip,
      playing: s.playing && !stopped, stopped: stopped,
      title: stopped ? "" : t.title, artist: stopped ? "" : t.artist,
      source: stopped ? "keine" : t.source, cover: stopped ? null : cover(s.track),
      colors: stopped ? null : t.colors, canSkip: !stopped && t.skip,
      volume: s.volume, muted: s.muted, bass: s.bass, treble: s.treble, loudness: s.loudness,
      bridge: s.bridge, macOnSonos: s.macOnSonos, track: s.track
    };
  }

  function emit(origin) {
    listeners = listeners.filter(function (l) {
      try { l(snapshot(), origin); return true; } catch (e) { return false; }   // z. B. neu geladener iFrame
    });
  }

  function status() {
    var v = snapshot();
    var state = v.stopped ? "STOPPED" : (v.playing ? "PLAYING" : "PAUSED_PLAYBACK");
    return {
      ok: true, step: 5, volume_max: 100,
      eq: { bass: v.bass, treble: v.treble, loudness: v.loudness },
      bridge: v.bridge,
      status: {
        name: v.name, model: v.model, ip: v.ip, state: state,
        state_label: { PLAYING: "spielt", PAUSED_PLAYBACK: "pausiert", STOPPED: "gestoppt" }[state],
        title: v.title, artist: v.artist, album: "", source: v.source,
        album_art: v.cover || "", can_skip: v.canSkip, volume: v.volume, muted: v.muted
      }
    };
  }

  function step(dir) {
    if (!snapshot().canSkip) return;
    s.track = (s.track + dir + TRACKS.length) % TRACKS.length;
    s.playing = true;
  }

  function api(path, body, origin) {
    body = body || {};
    switch (path) {
      case "status": return status();
      case "toggle": if (!airplayCut()) s.playing = !s.playing; break;
      case "next": step(1); break;
      case "prev": step(-1); break;
      case "mute": s.muted = !s.muted; break;
      case "volume":
        s.volume = clamp(body.value != null ? body.value : s.volume + (body.delta || 0), 0, 100);
        if (s.muted && body.delta) s.muted = false;
        break;
      case "eq":
        if (body.bass != null) s.bass = clamp(body.bass, -10, 10);
        if (body.treble != null) s.treble = clamp(body.treble, -10, 10);
        if (typeof body.loudness === "boolean") s.loudness = body.loudness;
        break;
      case "preset":
        if (!PRESETS[body.key]) return { ok: false, error: "Unbekanntes Preset." };
        s.bass = PRESETS[body.key][0]; s.treble = PRESETS[body.key][1];
        break;
      case "bridge":
        s.bridge = !!body.on;
        if (!s.bridge) s.macOnSonos = false;
        break;
      default: return { ok: false, error: "Unbekannter Befehl" };
    }
    emit(origin || "api");
    return status();
  }

  function set(patch, origin) {
    for (var k in patch) s[k] = patch[k];
    emit(origin || "set");
  }

  window.SonosDemo = {
    tracks: TRACKS, cover: cover, get: snapshot, api: api, set: set,
    on: function (fn) { listeners.push(fn); return function () { listeners = listeners.filter(function (l) { return l !== fn; }); }; }
  };
})();
