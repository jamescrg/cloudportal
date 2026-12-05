"""The Test role: an account for someone outside to try the Firefox
extension with (a reviewer at Mozilla, say), kept to the Favorites page
and the extension's own.

The rule is a list of what such an account may open, and everything else
is refused, so a page added later is shut to it until it is listed here.
"""

from django.http import HttpResponseForbidden
from django.shortcuts import redirect

# Signing in and out
ALWAYS = {"login", "login-verify", "logout"}

# The Favorites page and the extension's popup
FAVORITES = {
    "favorites",
    "favorites-add",
    "favorites-edit",
    "favorites-delete",
    "favorites-home",
    "favorites-extension",
    "favorites-all",
    "favorites-list",
    "favorites-filter-keyword",
    "favorites-order-by",
    "favorites-form",
    "favorites-form-edit",
    "favorites-delete-htmx",
    "favorites-home-htmx",
    "favorites-bulk-delete",
    "favorites-bulk-move-folder",
    "site-icon",
    # each page reports the browser's time zone (static/js/time-zone.js)
    "settings-time-zone",
}

# The folder list beside the favorites, for folders of favorites alone;
# sharing a folder is left out, so the account never sees the other users
FOLDERS = {
    "folder-select",
    "folder-insert",
    "folder-update",
    "folder-delete",
    "folder-home",
    "folder-select-htmx",
    "folder-manage",
    "folder-manage-add",
    "folder-manage-rename",
    "folder-manage-home",
    "folder-manage-delete",
}


def allowed_for_test(request, match):
    """Whether a Test account may open what the request resolves to."""
    name = match.view_name
    if name in ALWAYS or name in FAVORITES:
        return True
    if name in FOLDERS:
        return match.kwargs.get("page") == "favorites"
    if name == "folders-tree":
        return request.GET.get("page") == "favorites"
    if name == "change-page":
        return match.kwargs.get("session_key") == "favorites_page"
    return False


class TestRoleMiddleware:
    """Keeps an account whose role is Test to the Favorites page. The home
    page, where signing in lands, sends it on to Favorites; anything else
    it is not allowed is refused."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or user.role != "TEST":
            return None
        match = request.resolver_match
        if allowed_for_test(request, match):
            return None
        if match.view_name in ("home", "home-index") and request.method == "GET":
            return redirect("favorites")
        return HttpResponseForbidden("This account is for the Favorites page only.")
