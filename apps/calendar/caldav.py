"""A CalDAV calendar, as much of one as the Fastmail sync needs
(apps.calendar.fastmail): finding an account's calendars, listing what one
holds, and reading, writing and deleting its event files. Each event, with
all the occurrences of one that repeats, is one iCalendar file in the
calendar's folder, known by its name there and by an etag that changes
whenever the file does.

Spoken with requests and the standard library's XML alone.
"""

from urllib.parse import unquote, urljoin, urlsplit
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import requests

DAV = "{DAV:}"
CAL = "{urn:ietf:params:xml:ns:caldav}"
TIMEOUT = 30
# How many files one report asks for
BATCH = 50

PROPFIND_PRINCIPAL = (
    '<d:propfind xmlns:d="DAV:"><d:prop><d:current-user-principal/></d:prop>'
    "</d:propfind>"
)
PROPFIND_HOME = (
    '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
    "<d:prop><c:calendar-home-set/></d:prop></d:propfind>"
)
PROPFIND_CALENDARS = (
    '<d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
    "<d:prop><d:resourcetype/><d:displayname/>"
    "<c:supported-calendar-component-set/></d:prop></d:propfind>"
)
PROPFIND_ETAGS = (
    '<d:propfind xmlns:d="DAV:"><d:prop><d:getetag/><d:resourcetype/></d:prop>'
    "</d:propfind>"
)


class CalDAVError(Exception):
    """The server refused, or answered with something that cannot be read."""


class Unauthorized(CalDAVError):
    """The username or the password was not taken."""


class Conflict(CalDAVError):
    """The file changed on the server since it was read (its etag moved),
    or one to be made is already there."""


def _session(username, password):
    session = requests.Session()
    session.auth = (username, password)
    session.headers["User-Agent"] = "CloudPortal-Calendar"
    return session


def _request(session, method, url, ok=(200, 201, 204, 207), **kwargs):
    try:
        response = session.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as error:
        raise CalDAVError(f"{method} failed: {error.__class__.__name__}") from error
    if response.status_code in (401, 403):
        raise Unauthorized(f"{method} was refused ({response.status_code})")
    if response.status_code == 412:
        raise Conflict(f"{method} found the file changed")
    if response.status_code not in ok:
        raise CalDAVError(f"{method} answered {response.status_code}")
    return response


def _xml(session, method, url, body, depth):
    """Ask in XML and read the answer, with the address that answered. A
    redirect is followed here, not by requests, which would ask again with
    GET; and only on the same host, as the password goes with it."""
    headers = {"Depth": depth, "Content-Type": "application/xml; charset=utf-8"}
    for _ in range(5):
        response = _request(
            session,
            method,
            url,
            ok=(200, 207, 301, 302, 307, 308),
            data=body.encode(),
            headers=headers,
            allow_redirects=False,
        )
        if response.status_code in (200, 207):
            break
        target = urljoin(url, response.headers.get("Location", ""))
        if urlsplit(target).netloc != urlsplit(url).netloc:
            raise CalDAVError(f"{method} was sent on to another server")
        url = target
    else:
        raise CalDAVError(f"{method} was sent round in circles")
    try:
        return ElementTree.fromstring(response.content), response.url
    except ElementTree.ParseError as error:
        raise CalDAVError(f"{method} answered what is not XML") from error


def _responses(tree):
    """Each thing a multistatus answer speaks of, as (href, the properties
    it has)."""
    for response in tree.iter(f"{DAV}response"):
        href = response.findtext(f"{DAV}href") or ""
        props = None
        for propstat in response.iter(f"{DAV}propstat"):
            if " 200 " in (propstat.findtext(f"{DAV}status") or " 200 "):
                props = propstat.find(f"{DAV}prop")
        yield href.strip(), props


def _href(props, name):
    found = props.find(name) if props is not None else None
    return (found.findtext(f"{DAV}href") or "").strip() if found is not None else ""


def _folder(url):
    return url if url.endswith("/") else url + "/"


def same_folder(one, other):
    return unquote(urlsplit(one).path).rstrip("/") == unquote(
        urlsplit(other).path
    ).rstrip("/")


def discover(server, username, password):
    """The account's calendars that hold events, as [{"url", "name"}], in
    the server's order. From the server's address the account's own
    address is found, from that where its calendars are kept, and from
    there each calendar."""
    session = _session(username, password)
    start = urljoin(_folder(server), "/.well-known/caldav")
    try:
        tree, at = _xml(session, "PROPFIND", start, PROPFIND_PRINCIPAL, "0")
    except Unauthorized:
        raise
    except CalDAVError:
        # no well-known address: ask where the server itself is
        tree, at = _xml(session, "PROPFIND", server, PROPFIND_PRINCIPAL, "0")
    principal = next(
        (
            _href(props, f"{DAV}current-user-principal")
            for _, props in _responses(tree)
            if _href(props, f"{DAV}current-user-principal")
        ),
        "",
    )
    if not principal:
        raise CalDAVError("The server did not say whose account this is")
    principal = urljoin(at, principal)

    tree, at = _xml(session, "PROPFIND", principal, PROPFIND_HOME, "0")
    home = next(
        (
            _href(props, f"{CAL}calendar-home-set")
            for _, props in _responses(tree)
            if _href(props, f"{CAL}calendar-home-set")
        ),
        "",
    )
    if not home:
        raise CalDAVError("The server did not say where the calendars are")
    home = _folder(urljoin(at, home))

    tree, at = _xml(session, "PROPFIND", home, PROPFIND_CALENDARS, "1")
    calendars = []
    for href, props in _responses(tree):
        if props is None or props.find(f"{DAV}resourcetype/{CAL}calendar") is None:
            continue
        components = props.find(f"{CAL}supported-calendar-component-set")
        if components is not None:
            names = {comp.get("name") for comp in components.iter(f"{CAL}comp")}
            if names and "VEVENT" not in names:
                continue
        url = _folder(urljoin(at, href))
        name = (props.findtext(f"{DAV}displayname") or "").strip()
        calendars.append({"url": url, "name": name or "Calendar"})
    return calendars


class Calendar:
    """One calendar's folder of event files."""

    def __init__(self, url, username, password):
        self.url = _folder(url)
        self.session = _session(username, password)

    def _url(self, name):
        return self.url + name

    @staticmethod
    def _name(href):
        return href.rstrip("/").rsplit("/", 1)[-1]

    def list(self):
        """Every event file in the calendar, as {name: etag}."""
        tree, _ = _xml(self.session, "PROPFIND", self.url, PROPFIND_ETAGS, "1")
        found = {}
        for href, props in _responses(tree):
            if props is None or same_folder(urljoin(self.url, href), self.url):
                continue
            if props.find(f"{DAV}resourcetype/{DAV}collection") is not None:
                continue
            etag = (props.findtext(f"{DAV}getetag") or "").strip()
            if etag:
                found[self._name(href)] = etag
        return found

    def get_many(self, names):
        """The files named, as {name: (etag, text)}; one that is gone is
        left out."""
        found = {}
        names = list(names)
        for at in range(0, len(names), BATCH):
            end = at + BATCH
            batch = names[at:end]
            path = urlsplit(self.url).path
            hrefs = "".join(f"<d:href>{escape(path + name)}</d:href>" for name in batch)
            body = (
                '<c:calendar-multiget xmlns:d="DAV:" '
                'xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><d:getetag/>'
                f"<c:calendar-data/></d:prop>{hrefs}</c:calendar-multiget>"
            )
            tree, _ = _xml(self.session, "REPORT", self.url, body, "1")
            for href, props in _responses(tree):
                if props is None:
                    continue
                text = props.findtext(f"{CAL}calendar-data")
                etag = (props.findtext(f"{DAV}getetag") or "").strip()
                if text:
                    found[self._name(href)] = (etag, text)
        return found

    def get(self, name):
        """One file, as (etag, text), or None when it is gone."""
        response = _request(self.session, "GET", self._url(name), ok=(200, 404, 410))
        if response.status_code != 200:
            return None
        return response.headers.get("ETag", "").strip(), response.text

    def put(self, name, text, etag=None):
        """Write a file and return its new etag. With the etag it was read
        at, only when it has not changed since; without one, only when no
        file of the name is there. Conflict otherwise."""
        headers = {"Content-Type": "text/calendar; charset=utf-8"}
        if etag:
            headers["If-Match"] = etag
        else:
            headers["If-None-Match"] = "*"
        response = _request(
            self.session,
            "PUT",
            self._url(name),
            data=text.encode("utf-8"),
            headers=headers,
        )
        new = response.headers.get("ETag", "").strip()
        if not new:
            # a server that rewrites what it is given sends no etag back
            read = self.get(name)
            new = read[0] if read else ""
        return new

    def delete(self, name):
        """Delete a file. One already gone is deleted all the same."""
        _request(self.session, "DELETE", self._url(name), ok=(200, 204, 404, 410))
        return True
