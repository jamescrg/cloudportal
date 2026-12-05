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
    html = page_for(client, "matcha")
    assert "css/theme-matcha.css" in html
    assert "atmosphere.css" not in html
    assert 'class="atmos"' not in html


def test_matcha_lavender_builds_on_matcha(client):
    html = page_for(client, "matcha-lavender", atmosphere="on")
    assert "css/theme-matcha.css" in html
    assert "css/atmosphere.css" in html
    assert "css/theme-matcha-lavender.css" in html
    assert 'class="atmos"' in html


def test_matcha_mist_is_now_matcha_lavender(client):
    html = page_for(client, "matcha-mist", atmosphere="on")
    assert "css/theme-matcha-lavender.css" in html
    assert "css/theme-matcha-mist.css" not in html


def test_genmaicha_is_now_paper(client):
    session = client.session
    session["theme"] = "genmaicha"
    session.save()
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-paper.css" in html
    assert "css/theme-genmaicha.css" not in html


@pytest.mark.parametrize(
    "old", ["matcha-paper", "matcha-paper-sage", "matcha-paper-sun"]
)
def test_matcha_paper_is_gone_and_its_devices_are_on_paper(client, old):
    """A device still holding Matcha Paper, with the atmosphere or
    without, is shown Paper, which has none"""
    session = client.session
    session["theme"] = old
    session.save()
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-paper.css" in html
    assert "css/theme-matcha-paper" not in html
    assert "atmosphere.css" not in html
    assert "Matcha Paper" not in html


@pytest.mark.parametrize("old", ["hojicha", "hojicha-steam"])
def test_hojicha_is_gone_and_its_devices_are_on_papers_dark(client, old):
    """A device still holding Hojicha, with its steam or without, is
    moved to Paper held to the dark, and can then be let adapt"""
    session = client.session
    session["theme"] = old
    session.save()
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-paper.css" in html and 'data-scheme="dark"' in html
    assert "css/theme-hojicha" not in html and "atmosphere.css" not in html
    assert client.session["theme"] == "paper"
    assert client.session["theme_scheme"] == "dark"
    assert "Hojicha" not in html

    client.post(reverse("settings-theme-scheme"), {"scheme": ""})
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-paper.css" in html and "data-scheme" not in html


@pytest.mark.parametrize("gone", ["hojicha", "hojicha-steam"])
def test_a_theme_that_is_gone_cannot_be_chosen(client, gone):
    html = page_for(client, "matcha")
    assert "Hojicha" not in html
    client.post(reverse("settings-theme"), {"theme": gone})
    assert client.session["theme"] == "matcha"


def test_every_theme_has_its_stylesheet():
    from django.conf import settings

    from config.context import THEMES

    for name in THEMES - {"auto", "auto-atmosphere"}:
        assert (settings.BASE_DIR / "static" / "css" / f"theme-{name}.css").exists()


def test_the_page_offers_the_base_themes_and_an_atmosphere_switch(client):
    html = page_for(client, "matcha")
    assert "Matcha" in html and "Paper" in html and "Auto" in html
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
    client.post(reverse("settings-theme"), {"theme": "matcha-lavender"})
    client.post(reverse("settings-theme"), {"theme": "matcha"})
    assert client.session["theme"] == "matcha-lavender"
    client.post(reverse("settings-theme"), {"theme": "auto"})
    assert client.session["theme"] == "auto-atmosphere"
    client.post(reverse("settings-theme"), {"theme": "paper"})
    assert client.session["theme"] == "paper"


DARK = 'media="(prefers-color-scheme: dark)"'
LIGHT = 'media="(prefers-color-scheme: light)"'


def loaded(html, sheet):
    """The link that loads a stylesheet, from its address on"""
    return html.partition(sheet)[2][:120]


def test_auto_is_matcha_in_the_light_and_paper_in_the_dark(client):
    """Auto loads Paper over Matcha behind the device's dark, and is not
    held to a side; its atmosphere is Matcha Lavender's, in the light"""
    html = page_for(client, "auto")
    assert client.session["theme"] == "auto"
    assert html.index("css/theme-matcha.css") < html.index("css/theme-paper.css")
    assert DARK in loaded(html, "css/theme-paper.css")
    assert "css/theme-auto" not in html and "data-scheme" not in html
    assert "atmosphere.css" not in html and 'class="atmos"' not in html
    assert 'aria-label="Light or dark"' not in html

    client.post(reverse("settings-theme-atmosphere"), {"atmosphere": "on"})
    assert client.session["theme"] == "auto-atmosphere"
    html = client.get(reverse("settings")).content.decode()
    assert DARK in loaded(html, "css/theme-paper.css")
    assert LIGHT in loaded(html, "css/atmosphere.css")
    assert LIGHT in loaded(html, "css/theme-matcha-lavender.css")
    assert "css/theme-hojicha" not in html and 'class="atmos"' in html


def test_with_no_theme_chosen_it_follows_the_device_with_the_atmosphere(client, user):
    html = client.get(reverse("settings")).content.decode()
    assert DARK in loaded(html, "css/theme-paper.css")
    assert "css/atmosphere.css" in html and 'aria-checked="true"' in html


def test_the_sign_in_page_follows_the_device_as_auto_does():
    from django.test import Client

    html = Client().get(reverse("login")).content.decode()
    assert DARK in loaded(html, "css/theme-paper.css")
    assert "css/theme-auto" not in html


def test_the_theme_is_kept_for_the_device(client, user):
    client.post(reverse("settings-theme"), {"theme": "matcha"})
    html = client.get(reverse("settings")).content.decode()
    assert "css/theme-paper.css" not in html


def test_another_device_is_not_changed(client, user):
    from django.test import Client

    client.post(reverse("settings-theme"), {"theme": "matcha"})
    other = Client()
    other.force_login(user)
    html = other.get(reverse("settings")).content.decode()
    assert "css/atmosphere.css" in html


def test_a_theme_that_isnt_one_is_ignored(client, user):
    client.post(reverse("settings-theme"), {"theme": "../../secrets"})
    assert "theme" not in client.session
    assert client.get(reverse("settings")).status_code == 200


def test_paper_stands_alone(client):
    """Paper is laid over Matcha, has no atmosphere, and offers none"""
    html = page_for(client, "paper", atmosphere="on")
    assert client.session["theme"] == "paper"
    matcha = html.index("css/theme-matcha.css")
    paper = html.index("css/theme-paper.css")
    assert matcha < paper
    assert "atmosphere.css" not in html
    assert 'class="atmos"' not in html
    assert 'aria-label="Atmosphere"' not in html


def test_paper_can_be_held_to_light_or_dark(client):
    """Paper adapts to the device until it is held to a side; the
    page then says which, and letting it adapt takes that back"""
    html = page_for(client, "paper")
    assert "data-scheme" not in html
    assert 'aria-label="Light or dark"' in html

    client.post(reverse("settings-theme-scheme"), {"scheme": "dark"})
    html = client.get(reverse("settings")).content.decode()
    assert 'data-scheme="dark"' in html

    client.post(reverse("settings-theme-scheme"), {"scheme": "light"})
    assert 'data-scheme="light"' in client.get(reverse("settings")).content.decode()

    client.post(reverse("settings-theme-scheme"), {"scheme": "sepia"})
    assert "data-scheme" not in client.get(reverse("settings")).content.decode()


def test_only_paper_is_held_to_a_side(client):
    """A side chosen under Paper is not carried to another theme,
    which neither marks the page nor offers the choice"""
    page_for(client, "paper")
    client.post(reverse("settings-theme-scheme"), {"scheme": "dark"})
    html = page_for(client, "matcha")
    assert "data-scheme" not in html
    assert 'aria-label="Light or dark"' not in html


def test_paper_has_no_contrast_to_set(client):
    """The contrast that could be turned up or down is gone: the page
    neither offers it nor is marked with one a device still holds"""
    session = client.session
    session["theme_contrast"] = "low"
    session.save()
    html = page_for(client, "paper")
    assert "data-contrast" not in html
    assert 'aria-label="Contrast"' not in html
