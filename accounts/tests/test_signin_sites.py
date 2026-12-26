"""A sibling site (the packing lists) signs its visitor in with their
CloudPortal account: no consent page, a token that says who they are once
and opens nothing else (accounts/signin.py)."""

import base64
import hashlib
import importlib
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from django.apps import apps as django_apps
from django.conf import settings
from django.test import Client
from django.utils import timezone
from oauth2_provider.models import AccessToken, Application, RefreshToken

from accounts.models import CustomUser

pytestmark = pytest.mark.django_db

CALLBACK = "https://pack.cloud-portal.net/oauth"
VERIFIER = "p" * 64
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest())
    .rstrip(b"=")
    .decode()
)


@pytest.fixture
def pack():
    """Made by the migration; made again by it after a test that empties
    the database."""
    if not Application.objects.filter(client_id="pack").exists():
        migration = importlib.import_module("accounts.migrations.0054_signin_sites")
        migration.add_clients(django_apps, None)
    return Application.objects.get(client_id="pack")


@pytest.fixture
def user():
    return CustomUser.objects.create_user("Ollie", "ollie@gmail.com", "clawboy")


@pytest.fixture
def browser(user):
    client = Client()
    client.force_login(user)
    return client


def authorize(browser, **changes):
    query = {
        "response_type": "code",
        "client_id": "pack",
        "redirect_uri": CALLBACK,
        "state": "s1",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "scope": settings.SIGNIN_SCOPE,
        **changes,
    }
    return browser.get("/oauth/authorize/?" + urlencode(query))


def trade(code, verifier=VERIFIER):
    return Client().post(
        "/oauth/token/",
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": CALLBACK,
            "client_id": "pack",
            "code_verifier": verifier,
        },
    )


def token(browser):
    back = authorize(browser)
    assert back.status_code == 302, back.content
    code = parse_qs(urlparse(back["Location"]).query)["code"][0]
    response = trade(code)
    assert response.status_code == 200, response.content
    return response.json()["access_token"]


def whoami(access_token):
    return Client().get("/oauth/whoami/", HTTP_AUTHORIZATION=f"Bearer {access_token}")


def test_a_signed_in_visitor_is_sent_straight_back_with_a_code(browser, pack):
    back = authorize(browser)

    assert back.status_code == 302
    where = urlparse(back["Location"])
    assert f"{where.scheme}://{where.netloc}{where.path}" == CALLBACK
    query = parse_qs(where.query)
    assert query["state"] == ["s1"] and query["code"]
    assert query["iss"] == [settings.SITE_URL]


def test_a_signed_out_visitor_signs_in_here_first(pack):
    response = authorize(Client())

    assert response.status_code == 302
    assert "/accounts/login/" in response["Location"]


def test_the_token_says_who_signed_in(browser, pack, user):
    response = whoami(token(browser))

    assert response.status_code == 200
    assert response.json() == {"id": user.pk, "username": "Ollie"}


def test_the_token_is_good_for_one_answer_and_leaves_nothing(browser, pack):
    access_token = token(browser)

    assert whoami(access_token).status_code == 200
    assert whoami(access_token).status_code == 401
    assert not AccessToken.objects.exists()
    assert not RefreshToken.objects.exists()


def test_the_token_opens_neither_the_connector_nor_the_api(browser, pack):
    bearer = {"HTTP_AUTHORIZATION": f"Bearer {token(browser)}"}

    mcp = Client().post("/mcp", {}, content_type="application/json", **bearer)
    assert mcp.status_code == 401
    assert Client().get("/api/v1/sync", **bearer).status_code == 401
    assert Client().get("/api/v1/weather", **bearer).status_code == 401


def test_the_site_may_not_ask_for_more_than_who_it_is(browser, pack):
    for scope in (settings.CONNECTOR_SCOPE, f"signin {settings.CONNECTOR_SCOPE}"):
        back = authorize(browser, scope=scope)
        assert back.status_code == 302
        assert parse_qs(urlparse(back["Location"]).query)["error"] == ["invalid_scope"]


def test_no_other_app_may_ask_for_the_sign_in_scope(browser):
    Application.objects.create(
        name="Claude",
        client_id="https://claude.ai/oauth/test-client-metadata",
        client_type=Application.CLIENT_PUBLIC,
        authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        redirect_uris="https://claude.ai/api/mcp/auth_callback",
    )

    back = authorize(
        browser,
        client_id="https://claude.ai/oauth/test-client-metadata",
        redirect_uri="https://claude.ai/api/mcp/auth_callback",
    )

    assert back.status_code == 302
    assert parse_qs(urlparse(back["Location"]).query)["error"] == ["invalid_scope"]


def test_a_connector_token_is_not_told_who(browser, user):
    application = Application.objects.create(
        name="Claude",
        client_id="https://claude.ai/oauth/test-client-metadata",
        client_type=Application.CLIENT_PUBLIC,
        authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        redirect_uris="https://claude.ai/api/mcp/auth_callback",
    )
    AccessToken.objects.create(
        user=user,
        application=application,
        token="claudes-token",
        scope=settings.CONNECTOR_SCOPE,
        expires=timezone.now() + timedelta(hours=1),
    )

    assert whoami("claudes-token").status_code == 401
    assert whoami("").status_code == 401


def test_the_code_goes_nowhere_but_the_sites_own_address(browser, pack):
    response = authorize(browser, redirect_uri="https://pack.example.com/oauth")

    assert response.status_code == 400


def test_a_wrong_code_verifier_gets_no_token(browser, pack):
    code = parse_qs(urlparse(authorize(browser)["Location"]).query)["code"][0]

    assert trade(code, "w" * 64).status_code == 400


def test_a_test_account_signs_in_to_no_sibling_site(pack):
    tester = CustomUser.objects.create_user("tester", password="pw", role="TEST")
    client = Client()
    client.force_login(tester)

    assert authorize(client).status_code == 403


def test_the_discovery_documents_do_not_offer_the_sign_in_scope():
    for path in (
        "/.well-known/oauth-authorization-server",
        "/.well-known/oauth-protected-resource/mcp",
    ):
        data = Client().get(path).json()
        assert data["scopes_supported"] == [settings.CONNECTOR_SCOPE]


def test_the_brain_exercises_sign_in_the_same_way(browser, user):
    """The second sibling site, made by its own migration."""
    if not Application.objects.filter(client_id="brain").exists():
        migration = importlib.import_module(
            "accounts.migrations.0055_signin_site_brain"
        )
        migration.add_clients(django_apps, None)
    callback = "https://brain.cloud-portal.net/oauth"
    response = authorize(browser, client_id="brain", redirect_uri=callback)
    assert response.status_code == 302
    assert response["Location"].startswith(callback + "?")
    refused = authorize(browser, client_id="brain", redirect_uri=CALLBACK)
    assert refused.status_code == 400
