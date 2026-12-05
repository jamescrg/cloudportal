"""What is left of the site as an installed app, which it was for a while:
the address its service worker was fetched from, now answering with a
worker that removes the old one (static/js/service-worker.js).

It is public, as the old one was: a browser asks for it before anyone has
signed in, and nothing in it is anyone's."""

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.http import require_GET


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
