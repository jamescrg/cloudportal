"""What a phone's home screen needs of the site, which was for a while
installable as an app and is not now: a manifest that gives a shortcut
its icons, and the address the app's service worker was fetched from,
answering with a worker that removes the old one
(static/js/service-worker.js).

Both are public: a browser asks for them before anyone has signed in, and
nothing in them is anyone's."""

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.templatetags.static import static
from django.views.decorators.http import require_GET

# The name under a shortcut to the site on a phone's home screen; the
# site's own name (SITE_NAME) is its address, which is no name for that
APP_NAME = "CloudPortal"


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
    """A manifest that is there for its icons alone. The site is not an
    app: it is displayed in the browser, which keeps a phone from offering
    to install it, and a shortcut to it on the home screen opens a tab.
    But a phone draws that shortcut from the manifest's icons where there
    is one, and the maskable icon fills the launcher's shape, where the
    touch icon, with no manifest, sat as a dark square on a white disc.
    The dev site's is named apart, with the orange cloud."""
    dev = settings.ENV == "dev"
    colour = "orange" if dev else "matcha"
    name = f"{APP_NAME} Dev" if dev else APP_NAME
    response = JsonResponse(
        {
            "name": name,
            "short_name": name,
            "start_url": "/",
            "display": "browser",
            "icons": [
                _icon(colour, "192"),
                _icon(colour, "512"),
                _icon(colour, "maskable-512", "maskable"),
            ],
        },
        content_type="application/manifest+json",
    )
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
def service_worker(request):
    """The worker that takes the old one off, served from the site's root,
    where a browser holding the old one looks for its successor"""
    path = settings.BASE_DIR / "static" / "js" / "service-worker.js"
    response = HttpResponse(
        path.read_text(encoding="utf-8"), content_type="text/javascript"
    )
    response["Cache-Control"] = "no-cache"
    return response
