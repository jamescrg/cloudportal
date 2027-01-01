"""Virtual meetings on events: finding the join link a Zoom, Teams, Meet
or Webex invitation carries, and what goes out to other calendars for an
event that has one."""

import html
import re
from urllib.parse import quote_plus, urlsplit

from django.utils.html import linebreaks, urlize
from django.utils.safestring import mark_safe

URL = re.compile(r"https?://[^\s<>\"'\[\]()]+", re.IGNORECASE)

# Text a pasted invitation runs straight on into a link, with no space
# between ("...?pwd=abc123Meeting ID: 993 7034"): the link ends there
GLUED = re.compile(r"(Meeting ID|Passcode|Password)", re.IGNORECASE)

# The hosts of the meeting services, by the end of the host name
MEETING_HOSTS = (
    "zoom.us",
    "zoomgov.com",
    "meet.google.com",
    "teams.microsoft.com",
    "teams.live.com",
    "webex.com",
    "gotomeeting.com",
    "meet.goto.com",
)

# A location that only names the service, as Teams and Meet invitations
# give it: no place, so not kept as one
SERVICE_NAMES = re.compile(
    r"^(microsoft teams( meeting)?|google meet|zoom( meeting)?|webex( meeting)?)$",
    re.IGNORECASE,
)

# An HTML tag, which a link or an address in angle brackets is not
TAG = re.compile(r"<(?!https?://|mailto:|tel:)/?[a-zA-Z][^>]*>", re.IGNORECASE)

# The longest invitation text kept as an event's details: the full text of
# any meeting invitation, but not a pasted book
DETAILS_LIMIT = 20000


def _clean(url):
    return url.rstrip(".,;:!?")


def _host(url):
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_meeting_url(url):
    """Whether the link is one of the meeting services'."""
    host = _host(url)
    return any(
        host == suffix or host.endswith("." + suffix) for suffix in MEETING_HOSTS
    )


def urls_in(text):
    """The links in the text, in order."""
    text = GLUED.sub(lambda m: " " + m.group(0), text or "")
    return [_clean(match) for match in URL.findall(text)]


def find_meeting_url(text):
    """The first meeting service's link in the text, or ""."""
    for url in urls_in(text):
        if is_meeting_url(url):
            return url
    return ""


def is_link_only(text):
    """True when the text is nothing but one link."""
    text = (text or "").strip()
    return bool(text) and URL.fullmatch(text) is not None


def is_service_name(text):
    return bool(SERVICE_NAMES.match((text or "").strip()))


def plain_text(text):
    """Text that may be HTML (an invitation's description, as Google sends
    it) as plain text, its line breaks kept. A link in angle brackets, as
    Teams writes them ("Join the meeting now<https://...>"), is no tag and
    stays."""
    text = text or ""
    if not TAG.search(text):
        return text.strip()
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(p|div|li|h\d)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = TAG.sub("", text)
    text = html.unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def meeting_text(event):
    """An event's text as other calendars get it: the join link, then the
    details."""
    lines = []
    if event.meeting_url and event.meeting_url not in event.details:
        lines.append(f"Join: {event.meeting_url}")
    if event.details:
        lines.append(event.details)
    return "\n\n".join(lines)


def details_html(text):
    """An event's details as the dialog that shows it sets them out:
    escaped, the line breaks kept, and each link made one that opens in a
    new tab, so a dial-in or a second meeting link can be followed. The
    dialog cuts a long link to one line; its tooltip has the whole of it."""
    marked = urlize(text or "", autoescape=True)
    # (the href is escaped already)
    marked = re.sub(
        r'<a href="([^"]*)"',
        r'<a target="_blank" rel="noopener noreferrer" title="\1" href="\1"',
        marked,
    )
    return mark_safe(linebreaks(marked, autoescape=False))


def map_url(location):
    """A map's search for the location."""
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(location)


def meeting_host(url):
    """The host a meeting link names, shorn of "www.", to show beside the
    Join button: "zoom.us", "teams.microsoft.com"."""
    host = _host(url)
    return host[4:] if host.startswith("www.") else host


def split_join_line(text):
    """The "Join: <link>" line meeting_text writes first, taken back off a
    text that went out and has come home: (the link, the rest), or ("",
    the text) when it does not start with one."""
    first, _, rest = text.partition("\n")
    label, _, link = first.partition(" ")
    if label == "Join:" and is_link_only(link):
        return link.strip(), rest.strip()
    return "", text


# --- in invitations ---------------------------------------------------------

# The properties the services name their join link in, most specific first:
# RFC 7986's CONFERENCE, Google's own, and Teams' own
LINK_PROPERTIES = (
    "X-GOOGLE-CONFERENCE",
    "X-MICROSOFT-SKYPETEAMSMEETINGURL",
    "X-MICROSOFT-ONLINEMEETINGEXTERNALLINK",
)


def _values(vevent, name):
    value = vevent.get(name)
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _conference_url(vevent):
    """The CONFERENCE link for video, or the first that is a web link."""
    links = []
    for value in _values(vevent, "CONFERENCE"):
        url = str(value).strip()
        if not url.lower().startswith(("http://", "https://")):
            continue
        feature = str(getattr(value, "params", {}).get("FEATURE", "")).upper()
        links.append((0 if "VIDEO" in feature else 1, url))
    return min(links)[1] if links else ""


def invitation_meeting(vevent):
    """What an invitation says about its meeting: (meeting_url, location,
    details). The link is taken from the properties made for it, then from
    a meeting service's link in the location, the URL or the text. A
    location that is only the link, or only the service's name ("Microsoft
    Teams Meeting"), is no place, and is dropped."""
    location = str(vevent.get("LOCATION", "") or "").strip()
    details = plain_text(str(vevent.get("DESCRIPTION", "") or ""))[:DETAILS_LIMIT]

    url = _conference_url(vevent)
    for name in LINK_PROPERTIES:
        if not url:
            url = next(iter(urls_in(str(vevent.get(name, "") or ""))), "")
    if not url:
        url = (
            find_meeting_url(location)
            or find_meeting_url(str(vevent.get("URL", "") or ""))
            or find_meeting_url(details)
        )
    if not url and is_link_only(location):
        url = urls_in(location)[0]

    if is_link_only(location) or is_service_name(location):
        location = ""
    return url, location, details


def invitation_organizer(vevent):
    """The invitation's organizer: (name, email), blank when it names none."""
    organizer = vevent.get("ORGANIZER")
    if organizer is None:
        return "", ""
    email = str(organizer).strip()
    if email.lower().startswith("mailto:"):
        email = email.partition(":")[2]
    name = str(getattr(organizer, "params", {}).get("CN", "") or "").strip()
    return name, email.strip()
