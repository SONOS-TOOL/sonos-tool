/* Läuft in demo/iphone.html (der echten iPhone-Oberfläche) vor deren eigenem Skript.
 * Leitet /api/… auf den Beispiel-Lautsprecher um. Ist die Seite in die Webseite
 * eingebettet, teilt sie sich den Lautsprecher mit dem Menüleisten-Fenster dort. */
(function () {
  var S = null;
  try { if (window.parent !== window && window.parent.SonosDemo) S = window.parent.SonosDemo; } catch (e) { /* fremde Herkunft */ }
  S = S || window.SonosDemo;

  var realFetch = window.fetch ? window.fetch.bind(window) : null;
  window.fetch = function (url, opts) {
    var u = String(url);
    if (u.indexOf("/api/") !== 0) return realFetch(url, opts);
    var path = u.slice(5).split("?")[0];
    var body = opts && opts.body ? JSON.parse(opts.body) : undefined;
    return new Promise(function (resolve) {
      setTimeout(function () {
        var data = S.api(path, body, "iphone");
        resolve(new Response(JSON.stringify(data), { headers: { "Content-Type": "application/json" } }));
      }, 70);   // kleine Netzwerk-Verzögerung wie im WLAN
    });
  };

  // Änderungen aus dem Menüleisten-Fenster sofort zeigen (die Seite fragt sonst alle 2,5 s)
  S.on(function (_state, origin) {
    if (origin !== "iphone") window.dispatchEvent(new Event("pageshow"));
  });
})();
