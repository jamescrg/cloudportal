from . import settings


def env(request):
    return {
        "env": settings.ENV,
    }


def site_handle(request):
    return {
        "site_handle": settings.SITE_NAME,
    }


# The atmospheric variants. Matcha Lavender is Matcha's colours, with the
# atmosphere (static/css/atmosphere.css) and its own file on top. Auto's
# is the same by day and nothing by night, when Auto is Paper, which is
# flat (base.html loads the atmosphere behind a media condition).
THEME_VARIANTS = {
    "matcha-lavender": "matcha",
    "auto-atmosphere": "auto",
}

# The same the other way about: the atmospheric variant of each base theme
VARIANT_OF = {base: variant for variant, base in THEME_VARIANTS.items()}

# A device with nothing chosen: Auto, with the atmosphere
DEFAULT_THEME = "auto-atmosphere"

# Every theme a user may choose
# Auto follows the device: Matcha in the light, Paper's dark side in the
# dark. It has no stylesheet of its own (base.html loads Paper's behind a
# media condition, over Matcha's).
# Paper has no atmospheric variant: it is flat paper and ink, light or
# dark as the device is set (static/css/theme-paper.css)
THEMES = {"matcha", "auto", "paper", *THEME_VARIANTS}

# Paper alone can be held to its light or its dark side on a device;
# with neither chosen it adapts, light or dark as the device is set
THEME_SCHEMES = {"light", "dark"}

# Renamed themes, so a session still holding the old name keeps its theme

# Paper was Genmaicha; and Matcha Paper, which is gone, with its Sage and
# the Sun before it, goes to Paper, the nearest thing to it
RENAMED_THEMES = {
    "matcha-mist": "matcha-lavender",
    "genmaicha": "paper",
    "matcha-paper": "paper",
    "matcha-paper-sage": "paper",
    "matcha-paper-sun": "paper",
}

# Themes that are gone, each with the side of Paper its devices go to.
# Hojicha was the dark theme, and its Steam the same with the atmosphere:
# Paper held to the dark, which is Auto's night now too, where Hojicha's
# colours were.
RETIRED_THEMES = {
    "hojicha": "dark",
    "hojicha-steam": "dark",
}


def current_theme(request):
    """The theme this device is on. A device still holding a theme that
    is gone is moved to Paper for good, in its session, held to the side
    that theme went to or let adapt, so that it can afterwards be set
    like any other; a side left there from an earlier time on Paper is
    not kept."""
    if not hasattr(request, "session"):
        return DEFAULT_THEME
    name = request.session.get("theme", "")
    if name in RETIRED_THEMES:
        scheme = RETIRED_THEMES[name]
        name = request.session["theme"] = "paper"
        if scheme:
            request.session["theme_scheme"] = scheme
        else:
            request.session.pop("theme_scheme", None)
    return RENAMED_THEMES.get(name, name) or DEFAULT_THEME


def theme(request):
    """The theme is chosen per device, so it lives in the session alone.
    Nothing chosen (a new device, or one just signed in) follows the
    device, light or dark as it is set, with the atmosphere on."""
    name = current_theme(request)
    scheme = (
        request.session.get("theme_scheme", "") if hasattr(request, "session") else ""
    )
    return {
        "theme": name,
        "theme_base": THEME_VARIANTS.get(name, name),
        "theme_variant": name in THEME_VARIANTS,
        # Paper held to light or dark; empty, it adapts to the device
        "theme_scheme": (scheme if name == "paper" and scheme in THEME_SCHEMES else ""),
    }
