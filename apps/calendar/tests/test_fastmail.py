"""The calendar syncs with Fastmail, both ways, over CalDAV: events made
here go up as files, changes there come down, an event that repeats there
is laid out as its occurrences, and a change to one of those goes back as
that occurrence's exception. It syncs with Fastmail or with Google, never
both."""

import json
from datetime import time, timedelta, timezone as dt_timezone

import pytest
from django.urls import reverse
from django.utils import timezone
from icalendar import Calendar as ICalendar

import apps.calendar.fastmail as fastmail
import apps.calendar.google as google
import apps.calendar.sync as sync
from apps.calendar import caldav
from apps.calendar.models import CalendarSyncState, Event, PendingGoogleDeletion

from .fake_caldav import FakeServer

pytestmark = pytest.mark.django_db

MAIN = "https://caldav.example/dav/calendars/user/ollie/main/"
WORK = "https://caldav.example/dav/calendars/user/ollie/work/"
TODAY = timezone.localdate()
SOON = TODAY + timedelta(days=7)


def _stamp(day, clock="140000"):
    return f"{day:%Y%m%d}T{clock}Z"


def ics(body, uid="abc@example"):
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Fastmail//EN\r\n"
        f"BEGIN:VEVENT\r\nUID:{uid}\r\n{body}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )


def timed(day=SOON, summary="Dentist", extra=""):
    body = (
        f"DTSTART:{_stamp(day)}\r\nDTEND:{_stamp(day, '150000')}\r\nSUMMARY:{summary}"
    )
    return ics(body + (f"\r\n{extra}" if extra else ""))


def weekly(day=SOON, count=3, extra=""):
    return timed(day, "Class", f"RRULE:FREQ=WEEKLY;COUNT={count}" + extra)


@pytest.fixture
def server(monkeypatch):
    server = FakeServer(MAIN, WORK)
    monkeypatch.setattr(caldav, "Calendar", server.calendar)
    return server


@pytest.fixture
def connected(user, server):
    """The user syncing with Fastmail, its main calendar chosen."""
    user.calendar_sync = True
    user.calendar_sync_with = "fastmail"
    user.fastmail_credentials = json.dumps(
        {
            "username": "ollie@fastmail.com",
            "password": "app-pass",
            "offered": [{"url": MAIN, "name": "Main"}, {"url": WORK, "name": "Work"}],
            "calendars": [{"url": MAIN, "name": "Main"}],
        }
    )
    user.save()
    return user


def _local(user, **fields):
    fields = {"date": SOON, "description": "Lunch"} | fields
    return Event.objects.create(user=user, **fields)


def _vevents(server, name, url=MAIN):
    return list(ICalendar.from_ical(server.text(url, name)).walk("VEVENT"))


# --- one or the other --------------------------------------------------------


def test_the_calendar_syncs_with_the_one_chosen(connected):
    connected.google_credentials = '{"token": "x"}'

    assert sync.remote_for(connected) is fastmail
    assert fastmail.check_credentials(connected)
    assert not google.check_credentials(connected)

    connected.calendar_sync_with = "google"
    assert sync.remote_for(connected) is google
    assert google.check_credentials(connected)
    assert not fastmail.check_credentials(connected)


def test_sync_off_sends_nothing(connected, server):
    connected.calendar_sync = False
    connected.save()

    assert sync.push_event(_local(connected)) == "skipped"
    assert server.writes == []


# --- sending up --------------------------------------------------------------


def test_an_event_made_here_goes_up_as_a_file(connected, server):
    event = _local(
        connected,
        start_time=time(9),
        end_time=time(10),
        location="Room 4",
        meeting_url="https://zoom.us/j/1",
        details="Passcode: 1234",
    )

    assert sync.push_event(event) == "ok"

    event.refresh_from_db()
    assert event.google_id.endswith(".ics")
    assert event.google_synced_at == event.updated_at
    (vevent,) = _vevents(server, event.google_id)
    assert str(vevent["SUMMARY"]) == "Lunch"
    assert str(vevent["LOCATION"]) == "Room 4"
    assert str(vevent["URL"]) == "https://zoom.us/j/1"
    assert str(vevent["DESCRIPTION"]) == "Join: https://zoom.us/j/1\n\nPasscode: 1234"
    assert vevent["DTSTART"].dt == event.start_at


def test_an_all_day_event_goes_up_as_a_date(connected, server):
    event = _local(connected, end_date=SOON + timedelta(days=2))
    sync.push_event(event)

    event.refresh_from_db()
    (vevent,) = _vevents(server, event.google_id)
    assert vevent["DTSTART"].dt == SOON
    assert vevent["DTEND"].dt == SOON + timedelta(days=3)


def test_a_change_goes_into_the_file_in_place(connected, server):
    server.add(
        MAIN,
        "abc.ics",
        timed(extra="ATTENDEE;CN=Ann:mailto:ann@example.org\r\nX-KEPT:yes"),
    )
    fastmail.sync_from_fastmail(connected)
    event = Event.objects.get(user=connected)
    event.description = "Dentist, moved"
    event.save()

    assert sync.push_event(event) == "ok"

    (vevent,) = _vevents(server, "abc.ics")
    assert str(vevent["SUMMARY"]) == "Dentist, moved"
    # what the file held besides is still there
    assert str(vevent["UID"]) == "abc@example"
    assert "ann@example.org" in str(vevent["ATTENDEE"])
    assert str(vevent["X-KEPT"]) == "yes"
    # and the change is not taken for Fastmail's on the next look
    assert fastmail.sync_from_fastmail(connected)["updated"] == 0


def test_a_file_changed_under_us_fails_the_push_and_is_tried_again(connected, server):
    server.add(MAIN, "abc.ics", timed())
    fastmail.sync_from_fastmail(connected)
    event = Event.objects.get(user=connected)
    event.description = "Mine"
    event.save()
    real = server.calendar

    class Raced(type(real(MAIN))):
        def get(self, name):
            read = super().get(name)
            server.add(MAIN, name, timed(summary="Theirs"))
            return read

    fastmail.caldav.Calendar = lambda url, *a: Raced(server, url)
    assert sync.push_event(event) == "failed"
    fastmail.caldav.Calendar = real

    # local wins: the look keeps the change made here, and the retry sends it
    assert fastmail.sync_from_fastmail(connected)["skipped"] == 1
    assert sync.reconcile(connected)["pushed"] == 1
    assert str(_vevents(server, "abc.ics")[0]["SUMMARY"]) == "Mine"


def test_a_delete_here_removes_the_file(connected, server):
    event = _local(connected)
    sync.push_event(event)
    event.refresh_from_db()

    assert sync.delete_event_remote(event) == "ok"
    assert server.calendars[MAIN] == {}


def test_a_delete_while_fastmail_is_down_is_queued_and_drained(connected, server):
    event = _local(connected)
    sync.push_event(event)
    event.refresh_from_db()
    server.down = True

    assert sync.delete_event_remote(event) == "failed"
    assert PendingGoogleDeletion.objects.filter(user=connected).count() == 1

    server.down = False
    assert sync.reconcile(connected)["deleted"] == 1
    assert server.calendars[MAIN] == {}


# --- bringing down -----------------------------------------------------------


def test_the_first_look_takes_on_what_is_today_or_later(connected, server):
    server.add(MAIN, "old.ics", timed(TODAY - timedelta(days=30), "Long ago"))
    server.add(
        MAIN,
        "new.ics",
        timed(
            extra="LOCATION:Microsoft Teams Meeting\r\n"
            "X-MICROSOFT-SKYPETEAMSMEETINGURL:https://teams.microsoft.com/l/meetup-join/1\r\n"
            "DESCRIPTION:Bring the book\r\n"
            "ORGANIZER;CN=School:mailto:office@school.example"
        ),
    )

    counts = fastmail.sync_from_fastmail(connected)

    assert counts["created"] == 1
    event = Event.objects.get(user=connected)
    assert event.description == "Dentist"
    assert event.google_id == "new.ics"
    assert event.google_synced_at == event.updated_at
    assert event.ical_uid == "abc@example"
    assert event.meeting_url == "https://teams.microsoft.com/l/meetup-join/1"
    assert event.location is None
    assert event.details == "Bring the book"
    assert event.organizer_email == "office@school.example"
    assert event.start_at.astimezone(dt_timezone.utc).hour == 14
    # nothing to send back
    assert sync.reconcile(connected)["pushed"] == 0


def test_a_change_on_fastmail_comes_down(connected, server):
    server.add(MAIN, "abc.ics", timed())
    fastmail.sync_from_fastmail(connected)

    server.add(MAIN, "abc.ics", timed(summary="Dentist, rescheduled"))
    counts = fastmail.sync_from_fastmail(connected)

    assert counts["updated"] == 1
    assert Event.objects.get(user=connected).description == "Dentist, rescheduled"
    # and an unchanged calendar is not read again
    assert fastmail.sync_from_fastmail(connected) == dict.fromkeys(counts, 0)


def test_a_file_gone_from_fastmail_takes_its_event(connected, server):
    server.add(MAIN, "abc.ics", timed())
    server.add(MAIN, "kept.ics", timed(summary="Kept"))
    fastmail.sync_from_fastmail(connected)

    del server.calendars[MAIN]["abc.ics"]
    assert fastmail.sync_from_fastmail(connected)["deleted"] == 1
    assert [e.description for e in Event.objects.filter(user=connected)] == ["Kept"]


def test_one_with_a_change_not_yet_sent_is_kept_and_cut_loose(connected, server):
    server.add(MAIN, "abc.ics", timed())
    server.add(MAIN, "kept.ics", timed(summary="Kept"))
    fastmail.sync_from_fastmail(connected)
    event = Event.objects.get(user=connected, google_id="abc.ics")
    event.description = "Changed here"
    event.save()

    del server.calendars[MAIN]["abc.ics"]
    assert fastmail.sync_from_fastmail(connected)["detached"] == 1

    event.refresh_from_db()
    assert event.detached_from_google
    assert sync.push_event(event) == "skipped"


def test_an_empty_listing_is_not_believed(connected, server):
    server.add(MAIN, "abc.ics", timed())
    fastmail.sync_from_fastmail(connected)

    server.calendars[MAIN].clear()
    with pytest.raises(caldav.CalDAVError):
        fastmail.sync_from_fastmail(connected)

    assert Event.objects.filter(user=connected).count() == 1


def test_a_cancelled_event_goes(connected, server):
    server.add(MAIN, "abc.ics", timed())
    fastmail.sync_from_fastmail(connected)

    server.add(MAIN, "abc.ics", timed(extra="STATUS:CANCELLED"))
    fastmail.sync_from_fastmail(connected)

    assert not Event.objects.filter(user=connected).exists()


def test_a_task_in_the_calendar_is_passed_over(connected, server):
    todo = ics("SUMMARY:x").replace("VEVENT", "VTODO")
    server.add(MAIN, "todo.ics", todo)

    fastmail.sync_from_fastmail(connected)

    assert not Event.objects.filter(user=connected).exists()


def test_an_invitation_already_here_from_a_forward_is_joined(connected, server):
    here = _local(connected, ical_uid="abc@example", description="Dentist")
    server.add(MAIN, "abc.ics", timed(extra="ATTENDEE:mailto:ann@example.org"))

    result = sync.scheduled_sync(connected)

    # the first look comes before anything goes up, so it is not sent twice
    assert Event.objects.filter(user=connected).count() == 1
    assert list(server.calendars[MAIN]) == ["abc.ics"]
    here.refresh_from_db()
    assert here.google_id == "abc.ics"
    assert result["reconciled"]["pushed"] == 1
    assert "ann@example.org" in str(_vevents(server, "abc.ics")[0]["ATTENDEE"])


# --- events that repeat on Fastmail ------------------------------------------


def test_a_repeating_event_is_laid_out_as_its_occurrences(connected, server):
    server.add(MAIN, "class.ics", weekly())

    fastmail.sync_from_fastmail(connected)

    events = Event.objects.filter(user=connected).order_by("date")
    assert [e.date for e in events] == [SOON + timedelta(weeks=n) for n in range(3)]
    assert events[0].google_id == f"class.ics#{_stamp(SOON)}"
    assert all(e.series is None and e.ical_uid is None for e in events)
    state = CalendarSyncState.objects.get(user=connected)
    assert state.resources["repeating"] == {MAIN: ["class.ics"]}


def test_a_change_to_one_occurrence_goes_back_as_its_exception(connected, server):
    server.add(MAIN, "class.ics", weekly())
    fastmail.sync_from_fastmail(connected)
    second = Event.objects.filter(user=connected).order_by("date")[1]
    second.description = "Class, in room 2"
    second.save()

    assert sync.push_event(second) == "ok"

    master, exception = _vevents(server, "class.ics")
    assert str(master["SUMMARY"]) == "Class" and master.get("RRULE") is not None
    assert str(exception["SUMMARY"]) == "Class, in room 2"
    assert exception["RECURRENCE-ID"].dt == second.start_at
    assert str(exception["UID"]) == str(master["UID"])

    # it comes back down as the same three events, the one changed
    fastmail.sync_from_fastmail(connected)
    events = Event.objects.filter(user=connected).order_by("date")
    assert [e.description for e in events] == ["Class", "Class, in room 2", "Class"]


def test_a_delete_of_one_occurrence_excludes_its_date(connected, server):
    server.add(MAIN, "class.ics", weekly())
    fastmail.sync_from_fastmail(connected)
    second = Event.objects.filter(user=connected).order_by("date")[1]

    assert sync.delete_event_remote(second) == "ok"
    second.delete()

    (master,) = _vevents(server, "class.ics")
    assert master["EXDATE"].dts[0].dt == second.start_at
    fastmail.sync_from_fastmail(connected)
    assert Event.objects.filter(user=connected).count() == 2


def test_an_occurrence_removed_on_fastmail_goes_here(connected, server):
    server.add(MAIN, "class.ics", weekly())
    fastmail.sync_from_fastmail(connected)

    second = SOON + timedelta(weeks=1)
    server.add(MAIN, "class.ics", weekly(extra=f"\r\nEXDATE:{_stamp(second)}"))
    counts = fastmail.sync_from_fastmail(connected)

    assert counts["deleted"] == 1
    assert not Event.objects.filter(user=connected, date=second).exists()


def test_repeating_events_are_laid_out_again_as_the_year_moves_on(connected, server):
    server.add(MAIN, "class.ics", timed(SOON, "Class", "RRULE:FREQ=WEEKLY"))
    fastmail.sync_from_fastmail(connected)
    before = Event.objects.filter(user=connected).count()
    Event.objects.filter(user=connected).order_by("-date").first().delete()

    # the same day: the file has not changed, so it is not read again
    fastmail.sync_from_fastmail(connected)
    assert Event.objects.filter(user=connected).count() == before - 1

    state = CalendarSyncState.objects.get(user=connected)
    state.resources["laid_out"] = (TODAY - timedelta(days=1)).isoformat()
    state.save()
    fastmail.sync_from_fastmail(connected)
    assert Event.objects.filter(user=connected).count() == before


# --- several calendars -------------------------------------------------------


def _choose(user, *urls):
    found = fastmail.credentials(user)
    found["calendars"] = [
        c for url in urls for c in found["offered"] if c["url"] == url
    ]
    user.fastmail_credentials = json.dumps(found)
    user.save()


def test_each_chosen_calendar_syncs_and_new_events_go_to_the_main_one(
    connected, server
):
    _choose(connected, MAIN, WORK)
    server.add(WORK, "work.ics", timed(summary="Standup"))
    fastmail.sync_from_fastmail(connected)
    standup = Event.objects.get(user=connected)

    made = _local(connected)
    sync.push_event(made)
    made.refresh_from_db()
    assert made.google_id in server.calendars[MAIN]

    # a change to the one from Work goes back to Work
    standup.description = "Standup, late"
    standup.save()
    assert sync.push_event(standup) == "ok"
    assert str(_vevents(server, "work.ics", WORK)[0]["SUMMARY"]) == "Standup, late"
    assert "work.ics" not in server.calendars[MAIN]


def test_a_calendar_no_longer_chosen_takes_its_events_from_here(connected, server):
    _choose(connected, MAIN, WORK)
    server.add(MAIN, "main.ics", timed(summary="Mine"))
    server.add(WORK, "work.ics", timed(summary="Standup"))
    fastmail.sync_from_fastmail(connected)

    _choose(connected, MAIN)
    fastmail.drop_calendars(connected, [WORK])

    assert [e.description for e in Event.objects.filter(user=connected)] == ["Mine"]
    # and they stay on Fastmail
    assert "work.ics" in server.calendars[WORK]
    assert server.writes == []


def test_a_calendar_no_longer_chosen_leaves_the_events_made_here(connected, server):
    """They are the user's own, and only copies went up: they stay, and go
    to the main calendar."""
    _choose(connected, WORK)
    made = _local(connected, description="Made here")
    joined = _local(connected, description="Forwarded", ical_uid="abc@example")
    server.add(WORK, "abc.ics", timed(summary="Forwarded"))
    server.add(WORK, "theirs.ics", timed(summary="Theirs").replace("abc@", "xyz@"))
    sync.scheduled_sync(connected)
    assert Event.objects.filter(user=connected).count() == 3

    _choose(connected, MAIN)
    counts = fastmail.drop_calendars(connected, [WORK])

    assert counts["kept"] == 2 and counts["deleted"] == 1
    kept = Event.objects.filter(user=connected)
    assert {e.description for e in kept} == {"Made here", "Forwarded"}
    assert all(e.google_id is None and e.google_synced_at is None for e in kept)
    sync.scheduled_sync(connected)
    made.refresh_from_db()
    joined.refresh_from_db()
    assert made.google_id in server.calendars[MAIN]
    assert joined.google_id in server.calendars[MAIN]


def test_one_calendar_down_leaves_the_other_syncing(connected, server):
    _choose(connected, MAIN, WORK)
    server.add(MAIN, "main.ics", timed(summary="Mine"))
    real = server.calendar

    def flaky(url, *args):
        calendar = real(url)
        if url == WORK:
            calendar.list = lambda: (_ for _ in ()).throw(caldav.CalDAVError("down"))
        return calendar

    fastmail.caldav.Calendar = flaky
    with pytest.raises(caldav.CalDAVError):
        fastmail.sync_from_fastmail(connected)
    fastmail.caldav.Calendar = real

    assert Event.objects.filter(user=connected).count() == 1


# --- changing between them ---------------------------------------------------


def test_changing_the_calendar_synced_with_starts_afresh(client, user, server):
    event = _local(user, google_id="google-1")
    Event.objects.filter(pk=event.pk).update(google_synced_at=event.updated_at)
    PendingGoogleDeletion.objects.create(user=user, google_id="google-2")
    CalendarSyncState.objects.create(user=user, sync_token="tok")

    client.post(reverse("settings-calendar-options", args=["sync_with", "fastmail"]))

    user.refresh_from_db()
    event.refresh_from_db()
    assert user.calendar_sync_with == "fastmail"
    assert (event.google_id, event.google_synced_at) == (None, None)
    assert not PendingGoogleDeletion.objects.filter(user=user).exists()
    assert not CalendarSyncState.objects.filter(user=user).exists()


def test_a_link_alone_does_not_change_the_calendar_synced_with(client, user):
    client.get(reverse("settings-calendar-options", args=["sync_with", "fastmail"]))

    user.refresh_from_db()
    assert user.calendar_sync_with == "google"


def test_an_unknown_calendar_changes_nothing(client, user):
    client.post(reverse("settings-calendar-options", args=["sync_with", "outlook"]))

    user.refresh_from_db()
    assert user.calendar_sync_with == "google"


def test_the_scheduled_sync_visits_a_fastmail_user(connected, server):
    server.add(MAIN, "abc.ics", timed())

    assert sync.sync_all() == {"synced": 1, "failed": 0}
    assert Event.objects.filter(user=connected).count() == 1


def test_the_scheduled_sync_passes_over_one_not_connected(user):
    user.calendar_sync = True
    user.calendar_sync_with = "fastmail"
    user.save()

    assert sync.sync_all() == {"synced": 0, "failed": 0}


# --- Settings ----------------------------------------------------------------


@pytest.fixture
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(sync, "sync_soon", lambda user: calls.append(user.pk))
    return calls


def _post(client, **data):
    return client.post(reverse("settings-calendar-fastmail"), data)


def test_connecting_offers_the_accounts_calendars(client, user, monkeypatch, queued):
    user.calendar_sync = True
    user.calendar_sync_with = "fastmail"
    user.save()
    offered = [{"url": MAIN, "name": "Main"}, {"url": WORK, "name": "Work"}]
    seen = []
    monkeypatch.setattr(
        fastmail, "find_calendars", lambda u, p: seen.append((u, p)) or offered
    )

    _post(client, action="connect", username="ollie@fastmail.com", password="ab cd ef")

    user.refresh_from_db()
    # the spaces Fastmail shows an app password with are not part of it
    assert seen == [("ollie@fastmail.com", "abcdef")]
    # nothing is chosen for the user, and nothing syncs until they choose
    assert fastmail.calendar_urls(user) == []
    assert queued == []
    assert sync.sync_all() == {"synced": 0, "failed": 0}
    page = client.get(reverse("settings-calendar")).content.decode()
    assert "Connected to Fastmail as <strong>ollie@fastmail.com</strong>" in page
    assert "Work" in page and "abcdef" not in page


def test_a_password_not_taken_is_said_so(client, user, monkeypatch):
    def refuse(username, password):
        raise caldav.Unauthorized("no")

    monkeypatch.setattr(fastmail, "find_calendars", refuse)
    user.calendar_sync_with = "fastmail"
    user.save()

    response = _post(client, action="connect", username="o@fastmail.com", password="x")

    user.refresh_from_db()
    assert user.fastmail_credentials == ""
    page = client.get(response.url).content.decode()
    assert "did not take that address and password" in page


def test_choosing_calendars_and_the_main_one(client, connected, server, queued):
    server.add(MAIN, "main.ics", timed(summary="Mine"))
    fastmail.sync_from_fastmail(connected)

    _post(client, action="choose", calendars=[WORK], main=WORK)

    connected.refresh_from_db()
    assert fastmail.calendar_urls(connected) == [WORK]
    # Main is no longer chosen: what came from it leaves
    assert not Event.objects.filter(user=connected).exists()

    _post(client, action="choose", calendars=[MAIN, WORK], main=WORK)
    connected.refresh_from_db()
    assert fastmail.calendar_urls(connected) == [WORK, MAIN]


def test_a_calendar_not_offered_cannot_be_chosen(client, connected, server, queued):
    _post(client, action="choose", calendars=["https://evil.example/"], main="")

    connected.refresh_from_db()
    assert fastmail.calendar_urls(connected) == [MAIN]


def test_disconnecting_forgets_the_account_and_starts_afresh(client, connected, server):
    event = _local(connected)
    sync.push_event(event)

    _post(client, action="disconnect")

    connected.refresh_from_db()
    event.refresh_from_db()
    assert connected.fastmail_credentials == ""
    assert (event.google_id, event.google_synced_at) == (None, None)
    # it stays on Fastmail
    assert len(server.calendars[MAIN]) == 1


def test_another_users_account_is_not_touched(client, connected, other_user):
    other_user.fastmail_credentials = json.dumps({"username": "nico@fastmail.com"})
    other_user.save()

    _post(client, action="disconnect")

    other_user.refresh_from_db()
    assert "nico@fastmail.com" in other_user.fastmail_credentials


# --- a machine that is not production ----------------------------------------


def test_a_machine_told_not_to_sync_sends_and_fetches_nothing(
    client, connected, server, settings
):
    """The dev machine's data is production's, connected calendar and all."""
    settings.CALENDAR_SYNC = False
    connected.google_credentials = '{"token": "x"}'
    server.add(MAIN, "abc.ics", timed())

    assert sync.push_event(_local(connected)) == "skipped"
    assert sync.sync_all() == {"synced": 0, "failed": 0}
    sync.sync_user(connected.pk)
    connected.calendar_sync_with = "google"
    assert not google.check_credentials(connected)

    assert server.writes == []
    assert Event.objects.filter(user=connected).count() == 1
    page = client.get(reverse("settings-calendar")).content.decode()
    assert "it syncs with no calendar" in page
