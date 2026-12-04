"""The site as an installed app: a manifest, a service worker at the
site's root and an offline page, all three open to a browser that has
not signed in, and a worker that keeps nothing of the signed-in site."""

import json
from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db

WORKER = Path(settings.BASE_DIR) / "static" / "js" / "service-worker.js"


def test_the_manifest_installs_the_whole_site_as_a_window_of_its_own():
    response = Client().get("/manifest.webmanifest")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/manifest+json"
    manifest = json.loads(response.content)
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["name"].startswith("CloudPortal")
    assert manifest["short_name"] == manifest["name"]


def test_the_manifest_takes_the_colours_the_page_names():
    """The page leaves its bar and its ground, as the theme and the device
    show them, in cookies, or names them in the address; anything that
    is not a colour is not taken"""
    plain = json.loads(Client().get("/manifest.webmanifest").content)
    assert plain["theme_color"] == plain["background_color"] == "#f5f5f4"

    named = Client().get("/manifest.webmanifest?bar=%231c1a18&ground=%23201E1B")
    manifest = json.loads(named.content)
    assert manifest["theme_color"] == "#1c1a18"
    assert manifest["background_color"] == "#201e1b"
    assert manifest["id"] == "/" and manifest["start_url"] == "/"

    remembered = Client()
    remembered.cookies["app-bar"] = "%231c1a18"
    remembered.cookies["app-ground"] = "%23292623"
    manifest = json.loads(remembered.get("/manifest.webmanifest").content)
    assert manifest["theme_color"] == "#1c1a18"
    assert manifest["background_color"] == "#292623"

    odd = Client().get('/manifest.webmanifest?bar=red&ground=%23fff"},{')
    manifest = json.loads(odd.content)
    assert manifest["theme_color"] == manifest["background_color"] == "#f5f5f4"


def test_the_manifests_icons_are_files_that_exist():
    manifest = json.loads(Client().get("/manifest.webmanifest").content)
    sizes = {(icon["sizes"], icon["purpose"]) for icon in manifest["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    for icon in manifest["icons"]:
        assert icon["src"].startswith(settings.STATIC_URL)
        assert (Path(settings.BASE_DIR) / icon["src"].lstrip("/")).is_file()


def test_the_manifests_shortcuts_are_pages_of_the_site(client):
    manifest = json.loads(client.get("/manifest.webmanifest").content)
    assert manifest["shortcuts"]
    for shortcut in manifest["shortcuts"]:
        assert client.get(shortcut["url"]).status_code == 200


def test_the_worker_is_served_from_the_root_and_never_from_a_cache():
    response = Client().get("/service-worker.js")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/javascript")
    assert response["Cache-Control"] == "no-cache"
    assert response.content.decode() == WORKER.read_text()


def test_the_worker_keeps_static_files_and_the_offline_page_alone():
    """It answers a GET for a static file or a page of this site and
    nothing else, and a page is only ever fetched, never kept"""
    source = WORKER.read_text()
    assert 'if (request.method !== "GET") return;' in source
    assert "if (url.origin !== self.location.origin) return;" in source
    assert 'url.pathname.startsWith("/static/")' in source
    page = source.partition("async function page(")[2].partition("\n}\n")[0]
    assert page
    assert "cache.put" not in page and "cache.add" not in page


def test_what_the_worker_keeps_for_the_offline_page_exists():
    source = WORKER.read_text()
    listed = source.partition("const OFFLINE_PARTS = [")[2].partition("];")[0]
    assert listed
    for line in listed.splitlines():
        line = line.strip().rstrip(",").strip('"')
        if line.startswith("/static/"):
            assert (Path(settings.BASE_DIR) / line.lstrip("/")).is_file(), line


def test_the_offline_page_is_open_to_anyone():
    response = Client().get(reverse("web-app-offline"))
    assert response.status_code == 200
    assert "offline" in response.content.decode()


def test_a_page_links_the_manifest_and_loads_the_script(client):
    html = client.get("/").content.decode()
    assert 'rel="manifest"' in html and "/manifest.webmanifest" in html
    assert "js/web-app.js" in html
    assert 'name="theme-color"' in html


def test_the_sign_in_page_links_the_manifest_too():
    html = Client().get(reverse("login")).content.decode()
    assert 'rel="manifest"' in html and "js/web-app.js" in html
