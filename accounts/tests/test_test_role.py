"""The Test role: an account for someone outside to try the extension
with, kept to the Favorites page (accounts.middleware)."""

import json

import pytest
from django.urls import reverse

from accounts.models import CustomUser
from apps.favorites.models import Favorite
from apps.folders.models import Folder

pytestmark = pytest.mark.django_db


@pytest.fixture
def tester(client):
    user = CustomUser.objects.create_user("tester", password="pw", role="TEST")
    client.force_login(user)
    return user


def test_signing_in_lands_on_favorites(client, tester):
    for url in ("/", reverse("home")):
        response = client.get(url)
        assert response.status_code == 302 and response.url == reverse("favorites")
    assert client.get(reverse("favorites")).status_code == 200


CLOSED = [
    "/tasks/",
    "/contacts/",
    "/notes/",
    "/calendar/",
    "/weather/",
    "/search/",
    "/settings/",
    "/settings/users/",
    "/settings/security/",
    "/settings/notifications/",
    "/settings/calendar/",
    "/settings/connected/",
    "/lab/",
    "/admin/",
    "/accounts/password_change/",
    "/favorites/api/folders",
    "/oauth/authorize/",
]


@pytest.mark.parametrize("url", CLOSED)
def test_everything_else_is_refused(client, tester, url):
    assert client.get(url).status_code == 403
    assert client.post(url).status_code == 403


def test_every_page_of_the_site_is_shut_unless_listed(client, tester):
    """Walks the site's whole URL list, so a page added later is covered:
    whatever takes no arguments and is not on the Test list is refused."""
    from django.urls import URLPattern, URLResolver, get_resolver

    from accounts.middleware import ALWAYS, FAVORITES

    def routes(resolver, prefix=""):
        for entry in resolver.url_patterns:
            if isinstance(entry, URLResolver):
                yield from routes(entry, prefix + str(entry.pattern))
            elif isinstance(entry, URLPattern):
                yield prefix + str(entry.pattern), entry.name

    opened = []
    for route, name in routes(get_resolver()):
        if "<" in route or "(" in route or name in ALWAYS | FAVORITES:
            continue
        if name in ("home", "home-index", "folders-tree"):
            continue
        response = client.get("/" + route.lstrip("^").rstrip("$"))
        if response.status_code != 403:
            opened.append((route, response.status_code))
    assert not opened


def test_the_favorites_page_works(client, tester):
    client.post(
        reverse("favorites-form"), {"name": "Mozilla", "url": "https://mozilla.org"}
    )
    favorite = Favorite.objects.get(user=tester)

    assert client.get(reverse("favorites-list")).status_code == 200
    url = reverse("favorites-form-edit", args=[favorite.id])
    assert client.get(url).status_code == 200
    assert client.post(reverse("settings-time-zone"), {"time_zone": "UTC"})
    response = client.post(
        reverse("favorites-bulk-delete"),
        json.dumps({"favorite_ids": [favorite.id]}),
        content_type="application/json",
    )
    assert response.status_code == 204
    assert not Favorite.objects.filter(user=tester).exists()


def test_the_extension_popup_works(client, tester):
    url = reverse("favorites-extension")
    response = client.get(url, {"name": "Mozilla", "url": "https://mozilla.org"})
    assert response.status_code == 200
    assert "Mozilla" in response.content.decode()


def test_folders_of_favorites_alone(client, tester):
    assert client.get(reverse("folder-manage", args=["favorites"])).status_code == 200
    assert client.get(reverse("folders-tree"), {"page": "favorites"}).status_code == 200

    assert client.get(reverse("folder-manage", args=["tasks"])).status_code == 403
    add = reverse("folder-manage-add", args=["tasks"])
    assert client.post(add, {"name": "Work"}).status_code == 403
    assert client.get(reverse("folders-tree"), {"page": "tasks"}).status_code == 403
    assert client.get(reverse("folders-tree")).status_code == 403


def test_a_folder_cannot_be_shared_so_the_other_users_are_not_seen(client, tester):
    CustomUser.objects.create_user("somebody", password="pw")
    folder = Folder.objects.create(user=tester, page="favorites", name="Mine")
    url = reverse("folder-share", args=[folder.id, "favorites"])
    assert client.get(url).status_code == 403

    html = client.get(reverse("favorites")).content.decode()
    assert url not in html and "somebody" not in html
    html = client.get(reverse("folder-manage", args=["favorites"])).content.decode()
    assert "Mine" in html and url not in html


def test_the_nav_offers_favorites_and_logging_out_alone(client, tester):
    html = client.get(reverse("favorites")).content.decode()
    assert 'href="/favorites/"' in html
    assert reverse("logout") in html
    for url in ("/tasks/", "/contacts/", "/notes/", "/settings/", "/weather/"):
        assert f'href="{url}"' not in html
    assert reverse("search") not in html


def test_paging_is_for_the_favorites_list_alone(client, tester):
    ok = reverse("change-page", args=["favorites_page", "favoritesChanged", 2])
    assert client.get(ok).status_code == 204
    other = reverse("change-page", args=["theme", "favoritesChanged", 2])
    assert client.get(other).status_code == 403


def test_logging_out_works(client, tester):
    assert client.post(reverse("logout")).status_code in (200, 302)
    assert client.get(reverse("favorites")).status_code == 302


def test_an_ordinary_user_is_not_held_to_favorites(client):
    user = CustomUser.objects.create_user("plain", password="pw")
    client.force_login(user)
    assert client.get("/tasks/").status_code == 200
    assert client.get("/").status_code == 200


def test_an_admin_can_give_and_take_the_test_role(client):
    admin = CustomUser.objects.create_user("boss", password="pw", role="ADMIN")
    other = CustomUser.objects.create_user("guest", password="pw")
    client.force_login(admin)
    client.post(f"/settings/users/change-role/{other.id}/TEST/")
    other.refresh_from_db()
    assert other.role == "TEST"
    assert ">Test</a>" in client.get(reverse("settings-user-list")).content.decode()
