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

  // Any CSS colour as #rrggbb, by painting it: a theme's colours are
  // oklch and mixes, which not every browser reads in a theme-color
  function hex(colour) {
    var canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    var context = canvas.getContext("2d");
    if (!context) return null;
    context.fillStyle = colour;
    context.fillRect(0, 0, 1, 1);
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

  // The ground of what lies across the top of the page: the topmost
  // thing there that is painted solid. Everything under the point is
  // asked, front to back, not one thing and its parents: the phone's bar
  // lies behind its own buttons, as their neighbour, not around them.
  function topColour() {
    var stack = document.elementsFromPoint(window.innerWidth / 2, 1);
    for (var i = 0; i < stack.length; i++) {
      var colour = hex(getComputedStyle(stack[i]).backgroundColor);
      if (colour) return colour;
    }
    return null;
  }

  function paintBar() {
    var colour = topColour();
    if (!colour) return;
    var meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) {
      meta = document.createElement("meta");
      meta.name = "theme-color";
      document.head.appendChild(meta);
    }
    meta.content = colour;
  }

  var waiting;
  function paintBarSoon() {
    clearTimeout(waiting);
    waiting = setTimeout(paintBar, 150);
  }

  window.addEventListener("load", paintBar);
  window.addEventListener("resize", paintBarSoon);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintBarSoon);
})();
