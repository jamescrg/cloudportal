"""The CalDAV client reads what a server answers: where an account's
calendars are, what one holds, and its files; and writes a file only when
it is as it was read."""

import pytest
import requests

from apps.calendar import caldav

HOST = "https://caldav.example"
HOME = "/dav/calendars/user/ollie@example.com/"


def multistatus(*responses):
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
        + "".join(responses)
        + "</d:multistatus>"
    )


def response(href, props, status="HTTP/1.1 200 OK"):
    return (
        f"<d:response><d:href>{href}</d:href><d:propstat><d:prop>{props}</d:prop>"
        f"<d:status>{status}</d:status></d:propstat></d:response>"
    )


class Answer:
    def __init__(self, status=207, text="", headers=None):
        self.status_code = status
        self.text = text
        self.content = text.encode()
        self.headers = headers or {}
        self.url = ""


@pytest.fixture
def web(monkeypatch):
    """Canned answers by (method, path), and the requests made."""

    class Web:
        answers = {}
        asked = []

    def request(self, method, url, **kwargs):
        path = url.removeprefix(HOST)
        Web.asked.append((method, path, kwargs.get("headers", {})))
        answer = Web.answers.get((method, path), Answer(404))
        answer.url = url
        return answer

    Web.answers, Web.asked = {}, []
    monkeypatch.setattr(requests.Session, "request", request)
    return Web


def test_an_accounts_calendars_are_found_from_the_servers_address(web):
    web.answers = {
        ("PROPFIND", "/.well-known/caldav"): Answer(301, headers={"Location": "/dav/"}),
        ("PROPFIND", "/dav/"): Answer(
            text=multistatus(
                response(
                    "/dav/",
                    "<d:current-user-principal><d:href>/dav/principals/user/ollie@example.com/"
                    "</d:href></d:current-user-principal>",
                )
            )
        ),
        ("PROPFIND", "/dav/principals/user/ollie@example.com/"): Answer(
            text=multistatus(
                response(
                    "/dav/principals/user/ollie@example.com/",
                    f"<c:calendar-home-set><d:href>{HOME}</d:href></c:calendar-home-set>",
                )
            )
        ),
        ("PROPFIND", HOME): Answer(
            text=multistatus(
                response(HOME, "<d:resourcetype><d:collection/></d:resourcetype>"),
                response(
                    HOME + "main/",
                    "<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"
                    "<d:displayname>Personal</d:displayname>"
                    '<c:supported-calendar-component-set><c:comp name="VEVENT"/>'
                    "</c:supported-calendar-component-set>",
                ),
                response(
                    HOME + "tasks/",
                    "<d:resourcetype><d:collection/><c:calendar/></d:resourcetype>"
                    "<d:displayname>Tasks</d:displayname>"
                    '<c:supported-calendar-component-set><c:comp name="VTODO"/>'
                    "</c:supported-calendar-component-set>",
                ),
                response(
                    HOME + "inbox/", "<d:resourcetype><d:collection/></d:resourcetype>"
                ),
            )
        ),
    }

    found = caldav.discover(HOST, "ollie@example.com", "app-pass")

    assert found == [{"url": HOST + HOME + "main/", "name": "Personal"}]
    # the redirect was followed as the same question, not as a GET
    assert [method for method, _, _ in web.asked] == ["PROPFIND"] * 4


def test_a_redirect_to_another_server_is_not_followed(web):
    web.answers = {
        ("PROPFIND", "/.well-known/caldav"): Answer(
            301, headers={"Location": "https://elsewhere.example/dav/"}
        ),
    }

    with pytest.raises(caldav.CalDAVError):
        caldav.discover(HOST, "ollie@example.com", "app-pass")
    assert all(not path.startswith("https://elsewhere") for _, path, _ in web.asked)


def test_a_password_not_taken_is_unauthorized(web):
    web.answers = {("PROPFIND", "/.well-known/caldav"): Answer(401)}

    with pytest.raises(caldav.Unauthorized):
        caldav.discover(HOST, "ollie@example.com", "wrong")


def test_a_calendars_files_are_listed_with_their_etags(web):
    calendar = caldav.Calendar(HOST + HOME + "main", "ollie@example.com", "app-pass")
    web.answers = {
        ("PROPFIND", HOME + "main/"): Answer(
            text=multistatus(
                response(
                    HOME + "main/",
                    "<d:resourcetype><d:collection/></d:resourcetype>",
                ),
                response(
                    HOME + "main/abc.ics",
                    '<d:getetag>"e1"</d:getetag><d:resourcetype/>',
                ),
                response(
                    HOME + "main/with%20space.ics",
                    '<d:getetag>"e2"</d:getetag><d:resourcetype/>',
                ),
            )
        ),
    }

    assert calendar.list() == {"abc.ics": '"e1"', "with%20space.ics": '"e2"'}


def test_files_are_read_together(web):
    calendar = caldav.Calendar(HOST + HOME + "main/", "ollie@example.com", "app-pass")
    web.answers = {
        ("REPORT", HOME + "main/"): Answer(
            text=multistatus(
                response(
                    HOME + "main/abc.ics",
                    '<d:getetag>"e1"</d:getetag>'
                    "<c:calendar-data>BEGIN:VCALENDAR&#13;\nEND:VCALENDAR</c:calendar-data>",
                ),
                response(HOME + "main/gone.ics", "", "HTTP/1.1 404 Not Found"),
            )
        ),
    }

    found = calendar.get_many(["abc.ics", "gone.ics"])

    assert list(found) == ["abc.ics"]
    assert found["abc.ics"][0] == '"e1"'
    assert found["abc.ics"][1].startswith("BEGIN:VCALENDAR")


def test_a_file_is_written_only_as_it_was_read(web):
    calendar = caldav.Calendar(HOST + HOME + "main/", "ollie@example.com", "app-pass")
    web.answers = {
        ("PUT", HOME + "main/abc.ics"): Answer(204, headers={"ETag": '"e2"'}),
        ("PUT", HOME + "main/raced.ics"): Answer(412),
    }

    assert calendar.put("abc.ics", "BEGIN:VCALENDAR", '"e1"') == '"e2"'
    assert web.asked[-1][2]["If-Match"] == '"e1"'

    calendar.put("abc.ics", "BEGIN:VCALENDAR")
    assert web.asked[-1][2]["If-None-Match"] == "*"

    with pytest.raises(caldav.Conflict):
        calendar.put("raced.ics", "BEGIN:VCALENDAR", '"e1"')


def test_a_file_already_gone_is_deleted_all_the_same(web):
    calendar = caldav.Calendar(HOST + HOME + "main/", "ollie@example.com", "app-pass")

    assert calendar.delete("gone.ics") is True
    assert calendar.get("gone.ics") is None
