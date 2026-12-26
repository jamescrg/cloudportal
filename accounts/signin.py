"""Signing in to a sibling site with a CloudPortal account.

A site of the same household on its own address (the packing lists at
pack.cloud-portal.net) keeps no passwords: it sends its visitor here, as an
OAuth client of the site (settings.SIGNIN_SITES, made by a migration), and
is told who signed in. That is all it is given. Its token carries the
sign-in scope alone, which opens neither Claude's connector nor the mobile
API, and is good for one answer from `whoami`: it is deleted as it is used,
so nothing is left to show under Connected Apps or to be refreshed.

No consent page is shown for these sites, which are the site's own. A Test
account (accounts.middleware) is kept from the authorize page as from
every other, so it signs in to none of them.
"""

import hashlib

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from oauth2_provider.models import AccessToken, RefreshToken
from oauth2_provider.scopes import BaseScopes


def _is_signin_site(application):
    return getattr(application, "client_id", None) in settings.SIGNIN_SITES


class Scopes(BaseScopes):
    """Which scopes an app may ask for: a sibling site the sign-in scope
    and nothing else, every other app (Claude, the Android apps) what the
    settings offer and never the sign-in scope. The discovery documents,
    which ask on no app's behalf, list what Claude may have."""

    def get_all_scopes(self):
        return {
            **settings.OAUTH2_PROVIDER["SCOPES"],
            settings.SIGNIN_SCOPE: "Know who you are",
        }

    def get_available_scopes(self, application=None, request=None, *args, **kwargs):
        if _is_signin_site(application):
            return [settings.SIGNIN_SCOPE]
        return list(settings.OAUTH2_PROVIDER["SCOPES"])

    def get_default_scopes(self, application=None, request=None, *args, **kwargs):
        if _is_signin_site(application):
            return [settings.SIGNIN_SCOPE]
        return list(settings.OAUTH2_PROVIDER["DEFAULT_SCOPES"])


def _refused():
    response = JsonResponse({"error": "invalid_token"}, status=401)
    response["WWW-Authenticate"] = 'Bearer error="invalid_token"'
    return response


@require_GET
def whoami(request):
    """Who signed in, for the sibling site holding the token: the account's
    id here, which never changes, and its username, which its owner may
    change. The token is spent by asking."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return _refused()
    checksum = hashlib.sha256(token.encode("utf-8")).hexdigest()
    access = (
        AccessToken.objects.select_related("user", "application")
        .filter(token_checksum=checksum)
        .first()
    )
    if access is None:
        return _refused()
    valid = access.is_valid([settings.SIGNIN_SCOPE]) and _is_signin_site(
        access.application
    )
    user = access.user
    RefreshToken.objects.filter(access_token=access).delete()
    access.delete()
    if not valid or user is None or not user.is_active or user.role == "TEST":
        return _refused()
    response = JsonResponse({"id": user.pk, "username": user.username})
    response["Cache-Control"] = "no-store"
    return response
