// Shell chooser: the native WebView exposes the PiSynapse bridge, a browser
// does not. External file so index.html needs no inline script (strict CSP).
(function () {
  var app = window.PiSynapse || (window.Capacitor && window.Capacitor.Plugins && window.Capacitor.Plugins.PiSynapse);
  location.replace(app ? 'app.html' : 'web.html');
})();
