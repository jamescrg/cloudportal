"""Themes: an original theme loads its own colours alone; an atmospheric
variant loads its base theme's colours, the shared atmosphere and its own
file, and draws the weather behind the page."""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def page_for(client, theme, atmosphere="off"):
    """The settings page on a theme. The atmosphere is on until turned
    off, and choosing a base theme keeps it as it is, so a test of a base
    alone turns it off first."""
    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": atmosphere})
    client.post(reverse("settings-theme"), {"theme": theme})
    return client.get(reverse("settings")).content.decode()


def test_original_theme_has_no_atmosphere(client):
    html = page_for(client, "hojicha")
    assert "css/theme-hojicha.css" in html
    assert "atmosphere.css" not in html
    assert 'class="atmos"' not in html


def test_matcha_lavender_builds_on_matcha(client):
    html = page_for(client, "matcha-lavender", atmosphere="on")
    assert "css/theme-matcha.css" in html
    assert "css/atmosphere.css" in html
    assert "css/theme-matcha-lavender.css" in html
    assert 'class="atmos"' in html


def test_matcha_paper_builds_on_matcha(client):
    html = page_for(client, "matcha-paper")
    matcha = html.index("css/theme-matcha.css")
    paper = html.index("css/theme-matcha-paper.css")
    assert matcha < paper
    assert "Matcha Paper" in html
    assert "atmosphere.css" not in html


def test_matcha_paper_sage_builds_on_matcha_paper(client):
    client.post(reverse("settings-theme"), {"theme": "matcha-paper"})
    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": "on"})
    assert client.session["theme"] == "matcha-paper-sage"
    html = client.get(reverse("settings")).content.decode()
    paper = html.index("css/theme-matcha-paper.css")
    atmosphere = html.index("css/atmosphere.css")
    sage = html.index("css/theme-matcha-paper-sage.css")
    assert paper < atmosphere < sage
    assert 'class="atmos"' in html and 'aria-checked="true"' in html
    assert "Matcha Paper Sage" not in html


def test_matcha_mist_is_now_matcha_lavender(client):
    html = page_for(client, "matcha-mist", atmosphere="on")
    assert "css/theme-matcha-lavender.css" in html
    assert "css/theme-matcha-mist.css" not in html


def test_matcha_paper_sun_is_now_matcha_paper_sage(client):
    session = client.session
    session["theme"] = "matcha-paper-sun"
    session.save()
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-matcha-paper-sage.css" in html
    assert "css/theme-matcha-paper-sun.css" not in html


def test_hojicha_steam_builds_on_hojicha(client):
    html = page_for(client, "hojicha-steam", atmosphere="on")
    hojicha = html.index("css/theme-hojicha.css")
    atmosphere = html.index("css/atmosphere.css")
    steam = html.index("css/theme-hojicha-steam.css")
    assert hojicha < atmosphere < steam
    assert 'class="atmos"' in html


def test_the_page_offers_the_base_themes_and_an_atmosphere_switch(client):
    html = page_for(client, "matcha")
    assert "Matcha" in html and "Hojicha" in html and "Auto" in html
    assert "Matcha Lavender" not in html
    assert 'role="switch"' in html and 'aria-checked="false"' in html


def test_the_atmosphere_switch_turns_the_variant_on_and_off(client):
    client.post(reverse("settings-theme"), {"theme": "matcha"})
    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": "on"})
    assert client.session["theme"] == "matcha-lavender"
    html = client.get(reverse("settings")).content.decode()
    assert 'aria-checked="true"' in html
    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": "off"})
    assert client.session["theme"] == "matcha"


def test_choosing_a_base_keeps_the_atmosphere(client):
    client.post(reverse("settings-theme"), {"theme": "hojicha-steam"})
    client.post(reverse("settings-theme"), {"theme": "matcha"})
    assert client.session["theme"] == "matcha-lavender"
    client.post(reverse("settings-theme"), {"theme": "auto"})
    assert client.session["theme"] == "auto-atmosphere"


def test_autos_atmosphere_follows_the_device(client):
    """Auto's variant loads both atmospheres, each behind the device's
    light or dark, over Auto's colours."""
    client.post(reverse("settings-theme"), {"theme": "auto"})
    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": "off"})
    assert client.session["theme"] == "auto"
    html = client.get(reverse("settings")).content.decode()
    assert "atmosphere.css" not in html and "disabled" not in html

    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": "on"})
    assert client.session["theme"] == "auto-atmosphere"
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-auto.css" in html and "css/atmosphere.css" in html
    lavender = html.index("css/theme-matcha-lavender.css")
    steam = html.index("css/theme-hojicha-steam.css")
    assert 'media="(prefers-color-scheme: light)"' in html[lavender:][:120]
    assert 'media="(prefers-color-scheme: dark)"' in html[steam:][:120]
    assert "css/theme-auto-atmosphere.css" not in html
    assert 'class="atmos"' in html


def test_with_no_theme_chosen_it_follows_the_device_with_the_atmosphere(client, user):
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-auto.css" in html
    assert "css/atmosphere.css" in html and 'aria-checked="true"' in html


def test_the_theme_is_kept_for_the_device(client, user):
    client.post(reverse("settings-theme"), {"theme": "hojicha"})
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-hojicha.css" in html


def test_another_device_is_not_changed(client, user):
    from django.test import Client

    client.post(reverse("settings-theme"), {"theme": "hojicha"})
    other = Client()
    other.force_login(user)
    html = other.get(reverse("settings")).content.decode()
    assert "css/theme-auto.css" in html


def test_a_theme_that_isnt_one_is_ignored(client, user):
    client.post(reverse("settings-theme"), {"theme": "../../secrets"})
    assert "theme" not in client.session
    assert client.get(reverse("settings")).status_code == 200


def test_genmaicha_stands_alone(client):
    """Genmaicha is laid over Matcha, has no atmosphere, and offers none"""
    html = page_for(client, "genmaicha", atmosphere="on")
    assert client.session["theme"] == "genmaicha"
    matcha = html.index("css/theme-matcha.css")
    genmaicha = html.index("css/theme-genmaicha.css")
    assert matcha < genmaicha
    assert "atmosphere.css" not in html
    assert 'class="atmos"' not in html
    assert 'aria-label="Atmosphere"' not in html


def test_genmaicha_can_be_held_to_light_or_dark(client):
    """Genmaicha adapts to the device until it is held to a side; the
    page then says which, and letting it adapt takes that back"""
    html = page_for(client, "genmaicha")
    assert "data-scheme" not in html
    assert 'aria-label="Light or dark"' in html

    client.post(reverse("settings-theme-scheme"), {"scheme": "dark"})
    html = client.get(reverse("settings")).content.decode()
    assert 'data-scheme="dark"' in html

    client.post(reverse("settings-theme-scheme"), {"scheme": "light"})
    assert 'data-scheme="light"' in client.get(reverse("settings")).content.decode()

    client.post(reverse("settings-theme-scheme"), {"scheme": "sepia"})
    assert "data-scheme" not in client.get(reverse("settings")).content.decode()


def test_only_genmaicha_is_held_to_a_side(client):
    """A side chosen under Genmaicha is not carried to another theme,
    which neither marks the page nor offers the choice"""
    page_for(client, "genmaicha")
    client.post(reverse("settings-theme-scheme"), {"scheme": "dark"})
    html = page_for(client, "matcha")
    assert "data-scheme" not in html
    assert 'aria-label="Light or dark"' not in html


def test_genmaichas_contrast_can_be_turned_up_or_down(client):
    """Genmaicha is at the medium contrast until it is turned up or down;
    the page then says which, and anything else puts it back"""
    html = page_for(client, "genmaicha")
    assert "data-contrast" not in html
    assert 'aria-label="Contrast"' in html

    client.post(reverse("settings-theme-contrast"), {"contrast": "low"})
    assert 'data-contrast="low"' in client.get(reverse("settings")).content.decode()

    client.post(reverse("settings-theme-contrast"), {"contrast": "high"})
    html = client.get(reverse("settings")).content.decode()
    assert 'data-contrast="high"' in html

    client.post(reverse("settings-theme-contrast"), {"contrast": "original"})
    html = client.get(reverse("settings")).content.decode()
    assert 'data-contrast="original"' in html

    client.post(reverse("settings-theme-contrast"), {"contrast": "medium"})
    assert "data-contrast" not in client.get(reverse("settings")).content.decode()


def test_only_genmaicha_has_a_contrast(client):
    """A contrast chosen under Genmaicha is not carried to another theme,
    which neither marks the page nor offers the choice"""
    page_for(client, "genmaicha")
    client.post(reverse("settings-theme-contrast"), {"contrast": "low"})
    html = page_for(client, "matcha")
    assert "data-contrast" not in html
    assert 'aria-label="Contrast"' not in html
