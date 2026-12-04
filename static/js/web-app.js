// The site as an installed app (apps/home/webapp.py): registers the
// service worker, sends what leads off the site to the device's browser,
// and keeps the colour of the window's bar (the phone's
// status bar, an installed window's title bar) the same as whatever is
// across the top of the page, in any theme, light or dark.

(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/service-worker.js").catch(function () {});
    });
  }

  // Running as an installed app, what leads off the site opens in the
  // device's own browser, as a tab there, rather than in a sheet laid
  // over the app or in the app's own window: a favorite, a link in a
  // note, the home page's web search. In a browser tab nothing changes.
  // Said at the click and at the submit, not once on load, so that
  // links swapped into the page later are reached too.
  function installed() {
    return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true;
  }

  function leavesTheSite(address) {
    try {
      var url = new URL(address, window.location.href);
      return /^https?:$/.test(url.protocol) && url.origin !== window.location.origin;
    } catch (error) {
      return false;
    }
  }

  function sendOut(element, address) {
    if (!installed() || element.target || !leavesTheSite(address)) return;
    element.target = "_blank";
    element.rel = "noopener";
  }

  document.addEventListener(
    "click",
    function (event) {
      var link = event.target.closest && event.target.closest("a[href]");
      if (link) sendOut(link, link.href);
    },
    true,
  );

  document.addEventListener(
    "submit",
    function (event) {
      var form = event.target;
      if (form && form.method === "get") sendOut(form, form.action);
    },
    true,
  );

  // The colour a point of the page shows, as #rrggbb, from the grounds
  // of the things given, back to front: painted one over another, since
  // a theme's colours are oklch and mixes, which not every browser reads
  // in a theme-color, and some are let through to what is behind them.
  // Nothing when they do not add up to a solid colour.
  function painted(elements) {
    var canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    var context = canvas.getContext("2d", { willReadFrequently: true });
    if (!context) return null;
    for (var i = elements.length - 1; i >= 0; i--) {
      context.fillStyle = getComputedStyle(elements[i]).backgroundColor;
      context.fillRect(0, 0, 1, 1);
    }
    var pixel = context.getImageData(0, 0, 1, 1).data;
    if (pixel[3] < 255) return null;
    return (
      "#" +
      [pixel[0], pixel[1], pixel[2]]
        .map(function (part) {
          return part.toString(16).padStart(2, "0");
        })
        .join("")
    );
  }

  // What lies across the top of the page: everything under a point there,
  // front to back, not one thing and its parents, since the phone's bar
  // lies behind its own buttons as their neighbour, not around them
  function topColour() {
    return painted(document.elementsFromPoint(window.innerWidth / 2, 1));
  }

  // The page's own ground
  function groundColour() {
    return painted([document.body, document.documentElement]);
  }

  // The bar of the window while a page is open is the theme-color, where
  // the browser reads one. The rest is the manifest's to say, and in
  // Firefox all of it is: the bar across the top is its theme_color and
  // the strip the system's buttons stand on its background_color, as is
  // the splash screen's ground everywhere. The manifest cannot see the
  // theme or whether the device is in the dark, so the two colours as
  // they are here are left in cookies, which go with the request for the
  // manifest, and it answers with them (webapp.py). A browser reads the
  // manifest again as the installed app is used, so the app follows a
  // change of theme, a visit behind.
  function remember(name, colour) {
    var entry = name + "=" + encodeURIComponent(colour);
    if (document.cookie.split("; ").indexOf(entry) !== -1) return;
    document.cookie = entry + "; path=/; max-age=31536000; SameSite=Lax; Secure";
  }

  function paintBar() {
    var bar = topColour();
    var ground = groundColour();
    if (bar) {
      var metas = document.querySelectorAll('meta[name="theme-color"]');
      var meta = metas[0];
      for (var i = 1; i < metas.length; i++) metas[i].remove();
      if (!meta) {
        meta = document.createElement("meta");
        meta.name = "theme-color";
        document.head.appendChild(meta);
      }
      meta.removeAttribute("media");
      meta.content = bar;
    }
    if (bar && ground) {
      remember("app-bar", bar);
      remember("app-ground", ground);
    }
  }

  var waiting;
  function paintBarSoon() {
    clearTimeout(waiting);
    waiting = setTimeout(paintBar, 150);
  }

  // As soon as the page is laid out, and again when everything is in
  document.addEventListener("DOMContentLoaded", paintBar);
  window.addEventListener("load", paintBar);
  window.addEventListener("resize", paintBarSoon);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintBarSoon);
})();
