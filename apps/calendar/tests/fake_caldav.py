"""A CalDAV calendar kept in memory, standing in for Fastmail's in tests:
what apps.calendar.caldav.Calendar does, on a dict of files."""

import itertools

from apps.calendar import caldav


class FakeServer:
    """The account's calendars, each {name: (etag, text)} by its url."""

    def __init__(self, *urls):
        self.calendars = {url: {} for url in urls}
        self.etags = itertools.count(1)
        self.writes = []
        self.down = False

    def calendar(self, url, username="ollie@fastmail.com", password="app-pass"):
        return FakeCalendar(self, url)

    def add(self, url, name, text):
        """Put a file there as Fastmail's own doing."""
        self.calendars[url][name] = (f'"{next(self.etags)}"', text)

    def text(self, url, name):
        return self.calendars[url][name][1]


class FakeCalendar:
    def __init__(self, server, url):
        self.server = server
        self.url = url
        self.files = server.calendars[url]

    def _check(self):
        if self.server.down:
            raise caldav.CalDAVError("down")

    def list(self):
        self._check()
        return {name: etag for name, (etag, _) in self.files.items()}

    def get_many(self, names):
        self._check()
        return {name: self.files[name] for name in names if name in self.files}

    def get(self, name):
        self._check()
        return self.files.get(name)

    def put(self, name, text, etag=None):
        self._check()
        held = self.files.get(name)
        if etag is None and held is not None:
            raise caldav.Conflict("there already")
        if etag is not None and (held is None or held[0] != etag):
            raise caldav.Conflict("changed")
        new = f'"{next(self.server.etags)}"'
        self.files[name] = (new, text)
        self.server.writes.append(("put", name))
        return new

    def delete(self, name):
        self._check()
        self.files.pop(name, None)
        self.server.writes.append(("delete", name))
        return True
