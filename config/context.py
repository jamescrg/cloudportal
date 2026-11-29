from . import settings


def env(request):
    return {
        "env": settings.ENV,
    }


def site_handle(request):
    return {
        "site_handle": settings.SITE_NAME,
    }


# The atmospheric variants: each is its base theme's colours, with the
# shared atmosphere (static/css/atmosphere.css) and its own file on top.
# Auto's follows the device, as Auto does: Matcha Lavender in the light,
# Hojicha Steam in the dark (base.html loads both, each behind a media
# condition).
THEME_VARIANTS = {
    "matcha-lavender": "matcha",
    "matcha-paper-sage": "matcha-paper",
    "hojicha-steam": "hojicha",
    "auto-atmosphere": "auto",
}

# The same the other way about: the atmospheric variant of each base theme
VARIANT_OF = {base: variant for variant, base in THEME_VARIANTS.items()}

# A device with nothing chosen: Auto, with the atmosphere
DEFAULT_THEME = "auto-atmosphere"

# Every theme a user may choose
# Genmaicha has no atmospheric variant: it is flat paper and ink, light or
# dark as the device is set (static/css/theme-genmaicha.css)
THEMES = {"matcha", "matcha-paper", "hojicha", "auto", "genmaicha", *THEME_VARIANTS}

# Genmaicha alone can be held to its light or its dark side on a device;
# with neither chosen it adapts, light or dark as the device is set
THEME_SCHEMES = {"light", "dark"}

# Genmaicha's contrast can be turned up or down on a device, for a screen
# that shows the page too dim or too bright against the words; with
# neither chosen it is at the medium. The original is Booklist's own page
# and card, which by day sit nearer one another than at the high.
THEME_CONTRASTS = {"original", "high", "low"}

# Renamed themes, so a session still holding the old name keeps its theme

RENAMED_THEMES = {
    "matcha-mist": "matcha-lavender",
    "matcha-paper-sun": "matcha-paper-sage",
}


def theme(request):
    """The theme is chosen per device, so it lives in the session alone.
    Nothing chosen (a new device, or one just signed in) follows the
    device, light or dark as it is set, with the atmosphere on."""
    name = request.session.get("theme", "") if hasattr(request, "session") else ""
    name = RENAMED_THEMES.get(name, name) or DEFAULT_THEME
    scheme = (
        request.session.get("theme_scheme", "") if hasattr(request, "session") else ""
    )
    contrast = (
        request.session.get("theme_contrast", "") if hasattr(request, "session") else ""
    )
    return {
        "theme": name,
        "theme_base": THEME_VARIANTS.get(name, name),
        "theme_variant": name in THEME_VARIANTS,
        # Genmaicha held to light or dark; empty, it adapts to the device
        "theme_scheme": (
            scheme if name == "genmaicha" and scheme in THEME_SCHEMES else ""
        ),
        # Genmaicha's contrast turned up or down; empty, it is medium
        "theme_contrast": (
            contrast if name == "genmaicha" and contrast in THEME_CONTRASTS else ""
        ),
    }
