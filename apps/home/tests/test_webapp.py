"""The site is no longer installable as an app: no page offers a manifest
or registers a worker, and the address the old worker came from answers
with one that removes it."""

from pathlib import Path

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

WORKER = Path(settings.BASE_DIR) / "static" / "js" / "service-worker.js"


def test_the_worker_is_served_from_the_root_and_never_from_a_cache():
    response = Client().get("/service-worker.js")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/javascript")
    assert response["Cache-Control"] == "no-cache"
    assert response.content.decode() == WORKER.read_text(encoding="utf-8")


def test_the_worker_removes_itself_and_what_was_kept_and_answers_nothing():
    source = WORKER.read_text(encoding="utf-8")
    assert "self.registration.unregister()" in source
    assert "caches.delete(name)" in source
    assert '"fetch"' not in source


def test_there_is_no_manifest_and_no_offline_page():
    assert Client().get("/manifest.webmanifest").status_code == 404
    assert Client().get("/offline/").status_code == 404


@pytest.mark.django_db
def test_a_page_offers_no_app_but_keeps_its_touch_icon(client):
    html = client.get(reverse("home")).content.decode()
    assert 'rel="manifest"' not in html
    assert "serviceWorker" not in html and "web-app.js" not in html
    assert "images/apple-touch-icon-" in html


@pytest.mark.django_db
def test_the_sign_in_page_offers_no_app_either():
    html = Client().get(reverse("login")).content.decode()
    assert 'rel="manifest"' not in html and "web-app.js" not in html
    assert "images/apple-touch-icon-" in html
