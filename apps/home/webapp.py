"""The site as an installed app: the manifest a browser reads to install
it, the service worker that keeps its static files to hand, and the page
shown when the network is gone.

All three are public. A browser fetches them before anyone has signed in,
and nothing in them is anyone's: the worker keeps static files and the
offline page only, never a page of the signed-in site."""

import re
from urllib.parse import unquote

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

# The pages a long press on the app's icon offers
SHORTCUTS = [
    ("Tasks", "/tasks/"),
    ("Calendar", "/calendar/"),
    ("Notes", "/notes/"),
    ("Contacts", "/contacts/"),
]

# The name under the app's icon and on its window; the site's own name
# (SITE_NAME) is its address, which is no name for an app
APP_NAME = "CloudPortal"

# The bar's colour and the page's ground, where the page has not yet said
# what they are. The theme and the device's light or dark are not to be
# seen from here, so the page leaves the two colours as it shows them in
# cookies (static/js/web-app.js), which come with the request for the
# manifest; they can be named in the address too.
BACKGROUND = "#f5f5f4"
COLOUR = re.compile(r"#[0-9a-f]{6}")


def _colour(request, name):
    for given in (request.GET.get(name), request.COOKIES.get(f"app-{name}")):
        value = unquote(given or "").lower()
        if COLOUR.fullmatch(value):
            return value
    return BACKGROUND


def _icon(colour, name, purpose="any"):
    size = "192x192" if name.endswith("192") else "512x512"
    return {
        "src": static(f"images/app-icon-{colour}-{name}.png"),
        "sizes": size,
        "type": "image/png",
        "purpose": purpose,
    }


@require_GET
def manifest(request):
    """The web app manifest. The dev site installs as an app of its own,
    named apart and with the orange cloud, so the two can sit side by side."""
    dev = settings.ENV == "dev"
    colour = "orange" if dev else "matcha"
    name = f"{APP_NAME} Dev" if dev else APP_NAME
    response = JsonResponse(
        {
            "id": "/",
            "name": name,
            "short_name": name,
            "description": "Personal home management app",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": _colour(request, "ground"),
            "theme_color": _colour(request, "bar"),
            "icons": [
                _icon(colour, "192"),
                _icon(colour, "512"),
                _icon(colour, "maskable-512", "maskable"),
            ],
            "shortcuts": [{"name": label, "url": url} for label, url in SHORTCUTS],
        },
        content_type="application/manifest+json",
    )
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
def service_worker(request):
    """The service worker, served from the site's root so that the whole
    site is in its scope (a worker under /static/ would reach only that)."""
    path = settings.BASE_DIR / "static" / "js" / "service-worker.js"
    response = HttpResponse(
        path.read_text(encoding="utf-8"), content_type="text/javascript"
    )
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
@never_cache
def offline(request):
    """What the worker shows in place of a page it could not fetch"""
    return render(request, "webapp/offline.html")
