"""The calendar for the Android app: GET /api/v1/calendar sends a window
of the user's events, and POST /api/v1/ops makes, changes and deletes them
as the event dialog does."""

from datetime import date, time, timedelta

import pytest
import requests
from django.utils import timezone

from apps.api import ops as op_types
from apps.api.tests.conftest import op
from apps.calendar import invitations, kosmos
from apps.calendar.models import (
    Event,
    EventGuest,
    EventReminder,
    EventSeries,
    PendingGoogleDeletion,
)

pytestmark = pytest.mark.django_db

NEXT_YEAR = timezone.localdate().year + 1
# A Monday two months or so off, well inside the year repeating events are
# made ahead
SOON = timezone.localdate() + timedelta(days=60)
DAY = SOON + timedelta(days=(7 - SOON.weekday()) % 7)


def iso(day):
    return day.isoformat()


def calendar(app, first=None, last=None, **query):
    first = first or DAY - timedelta(days=7)
    last = last or DAY + timedelta(days=30)
    response = app.client.get(
        "/api/v1/calendar",
        {"start": iso(first), "end": iso(last), **query},
        **app.headers(),
    )
    assert response.status_code == 200, response.content
    return response.json()


def titles(data):
    return [event["title"] for event in data["events"]]


def make(user, title="Dentist", day=DAY, **fields):
    return Event.objects.create(user=user, description=title, date=day, **fields)


def create(app, **fields):
    fields = {"title": "Dentist", "date": iso(DAY)} | fields
    result = app.ok(op("event.create", fields=fields))
    return Event.objects.get(pk=result["event_id"])


# --- the calendar ------------------------------------------------------------


def test_the_calendar_needs_a_token(app):
    response = app.client.get("/api/v1/calendar")

    assert response.status_code == 401
    assert "Bearer" in response["WWW-Authenticate"]


def test_the_calendar_is_read_only_and_has_no_trailing_slash(app):
    assert app.client.post("/api/v1/calendar", **app.headers()).status_code == 405
    assert app.client.get("/api/v1/calendar", **app.headers()).status_code == 200
    assert app.client.get("/api/v1/calendar/", **app.headers()).status_code == 404


def test_the_window_holds_the_events_that_touch_it(app, user, other_user):
    make(user, "Before", DAY - timedelta(days=8))
    make(user, "First day", DAY - timedelta(days=7))
    make(user, "Inside")
    make(user, "Last day", DAY + timedelta(days=30))
    make(user, "After", DAY + timedelta(days=31))
    make(user, "Runs in", DAY - timedelta(days=10), end_date=DAY - timedelta(days=7))
    make(user, "Ended", DAY - timedelta(days=10), end_date=DAY - timedelta(days=8))
    make(other_user, "Not mine")

    data = calendar(app)

    assert titles(data) == ["Runs in", "First day", "Inside", "Last day"]
    assert data["start"] == iso(DAY - timedelta(days=7))
    assert data["end"] == iso(DAY + timedelta(days=30))


def test_an_event_is_sent_as_kept(app, user):
    event = make(
        user,
        "Call with Lisbon",
        start_time=time(15, 0),
        end_time=time(16, 30),
        time_zone="Europe/Lisbon",
        location="https://meet.example/abc",
    )
    EventReminder.objects.create(event=event, channel="ntfy", amount=30, unit="minutes")
    EventGuest.objects.create(event=event, email="ana@example.com", name="Ana")

    [sent] = calendar(app)["events"]

    assert sent["id"] == event.id
    assert sent["title"] == "Call with Lisbon"
    assert sent["date"] == iso(DAY)
    assert sent["end_date"] is None
    assert (sent["start_time"], sent["end_time"]) == ("15:00", "16:30")
    assert sent["time_zone"] == "Europe/Lisbon"
    assert sent["location"] == "https://meet.example/abc"
    assert sent["series_id"] is None and sent["repeat"] is None
    [reminder] = sent["reminders"]
    assert reminder["channel"] == "ntfy" and reminder["time"] is None
    assert (reminder["amount"], reminder["unit"]) == (30, "minutes")
    assert sent["guests"] == [
        {
            "name": "Ana",
            "email": "ana@example.com",
            "status": "needs-action",
            "answer": "Invited",
        }
    ]
    assert sent["detached_from_google"] is False


def test_an_all_day_events_notification_has_its_time_of_day(app, user):
    event = make(user)
    EventReminder.objects.create(
        event=event, channel="email", amount=1, unit="days", time=time(8, 0)
    )

    [sent] = calendar(app)["events"]

    assert sent["start_time"] is None
    assert sent["reminders"][0]["time"] == "08:00"


def test_an_occurrence_carries_its_rule(app):
    first = create(app, repeat={"repeat": "weekly", "interval": 2})

    data = calendar(app, DAY, DAY + timedelta(days=28))

    assert [e["date"] for e in data["events"]] == [
        iso(DAY),
        iso(DAY + timedelta(days=14)),
        iso(DAY + timedelta(days=28)),
    ]
    sent = data["events"][0]
    first.refresh_from_db()
    assert sent["series_id"] == first.series_id
    assert sent["repeat"]["repeat"] == "weekly"
    assert sent["repeat"]["interval"] == 2
    assert sent["repeat"]["weekdays"] == [0]
    assert sent["repeat_summary"] == first.series.summary


def test_a_look_past_the_year_makes_the_occurrences(app, user):
    # From the first of the month, which every month has: one begun on the
    # 31st has a single occurrence in some windows of two months
    start = timezone.localdate().replace(day=1)
    create(app, date=iso(start), repeat={"repeat": "monthly"})
    far = start + timedelta(days=500)

    data = calendar(app, far, far + timedelta(days=62))

    assert len(data["events"]) >= 2


def test_the_holidays_in_the_window_are_sent(app):
    data = calendar(app, date(NEXT_YEAR, 12, 20), date(NEXT_YEAR + 1, 1, 5))

    assert {"date": f"{NEXT_YEAR}-12-25", "name": "Christmas Day"} in data["holidays"]
    assert f"{NEXT_YEAR + 1}-01-01" in [h["date"] for h in data["holidays"]]


def test_an_app_with_the_same_answer_is_told_nothing_changed(app, user):
    event = make(user)
    data = calendar(app)
    assert data["unchanged"] is False

    again = calendar(app, have=data["digest"])

    assert again == {
        "start": data["start"],
        "end": data["end"],
        "digest": data["digest"],
        "unchanged": True,
    }

    event.description = "Dentist, moved"
    event.save()
    changed = calendar(app, have=data["digest"])

    assert changed["unchanged"] is False
    assert changed["digest"] != data["digest"]
    assert titles(changed) == ["Dentist, moved"]


def test_an_event_deleted_is_no_longer_in_the_window(app, user):
    event = make(user)
    data = calendar(app)
    event.delete()

    after = calendar(app, have=data["digest"])

    assert after["unchanged"] is False and after["events"] == []


def test_a_window_that_cannot_be_read_is_refused(app):
    def get(**query):
        return app.client.get("/api/v1/calendar", query, **app.headers())

    assert get(start="2030-01-01").status_code == 400
    assert get(start="yesterday", end="2030-01-01").status_code == 400
    assert get(start="2030-02-01", end="2030-01-01").status_code == 400
    assert get(start="2030-01-01", end="2033-01-01").status_code == 400


def test_without_days_the_window_is_around_today(app, user):
    make(user, "Soon", timezone.localdate() + timedelta(days=3))

    response = app.client.get("/api/v1/calendar", **app.headers())

    assert titles(response.json()) == ["Soon"]


def test_the_channels_an_events_notification_may_go_by(app, user):
    assert calendar(app)["channels"] == ["email", "ntfy", "home"]
    assert calendar(app)["notify_by"] == "email"

    user.ntfy_topic = ""
    user.notify_by = "app"
    user.save()
    data = calendar(app)

    # Push needs ntfy set up, and the phone app shows tasks' only
    assert data["channels"] == ["email", "home"]
    assert data["notify_by"] == "email"


def test_kosmos_events_are_sent_when_asked_for(app, user, monkeypatch):
    assert calendar(app, kosmos="1")["kosmos_connected"] is False
    assert calendar(app, kosmos="1")["kosmos"] is None

    user.kosmos_url = "https://kosmos.example"
    user.kosmos_token = "token"
    user.save()
    rows = {
        "time_zone": "America/Chicago",
        "events": [
            {
                "id": 7,
                "title": "Hearing",
                "date": iso(DAY),
                "start_time": "09:30:00",
                "end_time": "10:00:00",
                "url": "https://kosmos.example/events/7",
                "matter": "Smith v. Jones",
            },
            {"id": 8, "title": "Filing deadline", "date": iso(DAY)},
        ],
    }
    monkeypatch.setattr(kosmos, "fetch", lambda user, first, last: rows)

    assert calendar(app)["kosmos"] is None
    data = calendar(app, kosmos="1")

    assert data["kosmos_connected"] is True
    hearing, deadline = data["kosmos"]
    assert hearing == {
        "id": "7",
        "title": "Hearing",
        "date": iso(DAY),
        "start_time": "09:30",
        "end_time": "10:00",
        "time_zone": "America/Chicago",
        "location": "",
        "matter": "Smith v. Jones",
        "url": "https://kosmos.example/events/7",
    }
    assert deadline["start_time"] is None


def test_a_kosmos_that_cannot_be_reached_sends_none(app, user, monkeypatch):
    user.kosmos_url = "https://kosmos.example"
    user.kosmos_token = "token"
    user.save()

    def fail(user, first, last):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(kosmos, "fetch", fail)

    data = calendar(app, kosmos="1")

    assert data["kosmos_connected"] is True
    assert data["kosmos"] is None


# --- making an event ---------------------------------------------------------


def test_an_all_day_event_is_made(app, user):
    event = create(app, location="12 Elm St")

    assert event.user == user
    assert event.description == "Dentist"
    assert event.date == DAY and event.end_date is None
    assert event.start_time is None and event.end_time is None
    assert event.location == "12 Elm St"
    assert event.series is None


def test_an_event_over_several_days(app):
    event = create(app, end_date=iso(DAY + timedelta(days=2)))

    assert event.end_date == DAY + timedelta(days=2)


def test_a_timed_event_is_kept_where_the_user_is(app):
    """Typed on a phone in Lisbon by a user whose zone is New York's: the
    same moment, in the user's zone as the site's dialog saves it."""
    event = create(app, start_time="15:00", end_time="16:00", time_zone="Europe/Lisbon")

    assert event.time_zone == "America/New_York"
    lisbon = event.in_zone("Europe/Lisbon")
    assert lisbon.date == DAY
    assert (lisbon.start_time, lisbon.end_time) == (time(15, 0), time(16, 0))


def test_a_timed_event_made_past_midnight_elsewhere_keeps_its_moment(app):
    event = create(app, start_time="01:00", end_time="02:00", time_zone="Europe/Lisbon")

    # New York is still on the evening before
    assert event.date == DAY - timedelta(days=1)
    assert event.in_zone("Europe/Lisbon").date == DAY


def test_a_start_with_no_end_runs_an_hour(app):
    event = create(app, start_time="09:00")

    assert (event.start_time, event.end_time) == (time(9, 0), time(10, 0))


def test_a_repeating_event_is_made_with_its_occurrences(app, user):
    event = create(
        app,
        repeat={"repeat": "weekly", "weekdays": [0, 2], "ends": "after", "count": 4},
    )

    series = EventSeries.objects.get(user=user)
    assert event.series == series
    days = list(series.occurrences.order_by("date").values_list("date", flat=True))
    assert days == [
        DAY,
        DAY + timedelta(days=2),
        DAY + timedelta(days=7),
        DAY + timedelta(days=9),
    ]


@pytest.mark.parametrize(
    "fields, word",
    [
        ({"title": "Tea"}, "4 or more"),
        ({"date": None}, "date is required"),
        ({"date": "soon"}, "YYYY-MM-DD"),
        ({"start_time": "9am"}, "HH:MM"),
        ({"start_time": "10:00", "end_time": "09:00"}, "after start"),
        ({"end_date": "2000-01-01"}, "End date"),
        ({"time_zone": "Mars/Olympus"}, "time zone"),
        ({"colour": "red"}, "Unknown fields"),
        ({"repeat": {"repeat": "hourly"}}, "repeat.repeat"),
    ],
)
def test_an_event_that_cannot_be_made_is_refused(app, fields, word):
    fields = {"title": "Dentist", "date": iso(DAY)} | fields

    [result] = app.send(op("event.create", fields=fields))

    assert result["ok"] is False and result["error"] == "invalid"
    assert word in result["message"]
    assert not Event.objects.exists()


def test_an_event_is_made_once_however_often_it_is_sent(app):
    make_it = op("event.create", fields={"title": "Dentist", "date": iso(DAY)})

    first = app.ok(make_it)
    second = app.ok(make_it)

    assert first == second
    assert Event.objects.count() == 1


def test_a_later_op_names_the_event_an_earlier_one_made(app):
    make_it = op("event.create", fields={"title": "Dentist", "date": iso(DAY)})
    remind = op(
        "event.set_reminders",
        event=f"op:{make_it['id']}",
        reminders=[{"channel": "email", "amount": 1, "unit": "days", "time": "08:00"}],
    )

    app.ok(make_it, remind)

    reminder = EventReminder.objects.get()
    assert reminder.event == Event.objects.get()
    assert reminder.time == time(8, 0)


# --- changing an event -------------------------------------------------------


def test_only_the_fields_named_change(app, user):
    event = make(
        user, start_time=time(9, 0), end_time=time(10, 0), location="12 Elm St"
    )

    app.ok(op("event.update", event=event.id, fields={"title": "Dentist, cleaning"}))

    event.refresh_from_db()
    assert event.description == "Dentist, cleaning"
    assert (event.date, event.start_time, event.end_time) == (
        DAY,
        time(9, 0),
        time(10, 0),
    )
    assert event.location == "12 Elm St"


def test_an_event_moves_and_becomes_all_day(app, user):
    event = make(user, start_time=time(9, 0), end_time=time(10, 0))

    app.ok(
        op(
            "event.update",
            event=event.id,
            fields={"date": iso(DAY + timedelta(days=1)), "start_time": None},
        )
    )

    event.refresh_from_db()
    assert event.date == DAY + timedelta(days=1)
    assert event.start_time is None and event.end_time is None


def test_times_changed_from_another_zone_keep_the_moment(app, user):
    event = make(user, start_time=time(9, 0), end_time=time(10, 0))

    app.ok(
        op(
            "event.update",
            event=event.id,
            fields={
                "date": iso(DAY),
                "end_date": None,
                "start_time": "20:00",
                "end_time": "21:30",
                "time_zone": "Europe/Lisbon",
            },
        )
    )

    event.refresh_from_db()
    lisbon = event.in_zone("Europe/Lisbon")
    assert (lisbon.date, lisbon.start_time, lisbon.end_time) == (
        DAY,
        time(20, 0),
        time(21, 30),
    )
    assert event.time_zone == "America/New_York"


def test_a_change_that_cannot_be_saved_leaves_the_event(app, user):
    event = make(user)

    [result] = app.send(op("event.update", event=event.id, fields={"title": "Tea"}))

    assert result["error"] == "invalid"
    event.refresh_from_db()
    assert event.description == "Dentist"


def test_another_users_event_is_not_there(app, other_user):
    event = make(other_user)

    [changed] = app.send(op("event.update", event=event.id, fields={"title": "Mine!"}))
    deleted = app.ok(op("event.delete", event=event.id))

    assert changed["error"] == "gone"
    assert deleted["ok"] is True
    assert Event.objects.filter(pk=event.pk, description="Dentist").exists()


def test_a_lone_event_is_given_a_repeat(app, user):
    event = make(user)

    app.ok(op("event.update", event=event.id, fields={"repeat": {"repeat": "daily"}}))

    event.refresh_from_db()
    assert event.series is not None
    assert event.series.occurrences.count() > 100


def weekly(app):
    first = create(app, repeat={"repeat": "weekly"})
    first.refresh_from_db()
    return list(first.series.occurrences.order_by("date"))


def test_a_change_to_one_occurrence_is_its_alone(app):
    first, second, third = weekly(app)[:3]

    app.ok(op("event.update", event=second.id, fields={"title": "Dentist, moved"}))

    for event in (first, second, third):
        event.refresh_from_db()
    assert second.description == "Dentist, moved"
    assert first.description == third.description == "Dentist"
    assert second.series_id == first.series_id


def test_a_change_to_this_and_following_reaches_the_later_ones(app):
    first, second, third = weekly(app)[:3]

    app.ok(
        op(
            "event.update",
            event=second.id,
            scope="following",
            fields={"title": "Hygienist"},
        )
    )

    for event in (first, second, third):
        event.refresh_from_db()
    assert first.description == "Dentist"
    assert second.description == third.description == "Hygienist"


def test_a_new_rule_from_an_occurrence_splits_the_series(app):
    first, second = weekly(app)[:2]

    app.ok(
        op(
            "event.update",
            event=second.id,
            scope="following",
            fields={"repeat": {"repeat": "daily"}},
        )
    )

    first.refresh_from_db()
    second.refresh_from_db()
    assert second.series_id != first.series_id
    assert first.series.until == second.date - timedelta(days=1)
    assert second.series.frequency == "daily"


def test_an_occurrence_told_not_to_repeat_stands_alone(app):
    first, second, third = weekly(app)[:3]

    app.ok(
        op("event.update", event=second.id, scope="following", fields={"repeat": None})
    )

    second.refresh_from_db()
    assert second.series is None
    assert not Event.objects.filter(pk=third.pk).exists()
    assert Event.objects.filter(pk=first.pk).exists()


def test_an_unknown_scope_is_refused(app):
    second = weekly(app)[1]

    [result] = app.send(
        op("event.update", event=second.id, scope="all", fields={"title": "Hygienist"})
    )

    assert result["error"] == "invalid" and "scope" in result["message"]


def test_guests_are_told_of_a_change(app, user, monkeypatch):
    event = make(user)
    EventGuest.objects.create(event=event, email="ana@example.com")
    told = []
    monkeypatch.setattr(invitations, "send_update", told.append)

    app.ok(op("event.update", event=event.id, fields={"location": "12 Elm St"}))
    app.ok(op("event.update", event=event.id, fields={"location": "12 Elm St"}))

    assert told == [event]


# --- deleting an event -------------------------------------------------------


def test_an_event_is_deleted_and_its_guests_told(app, user, monkeypatch):
    event = make(user)
    EventGuest.objects.create(event=event, email="ana@example.com")
    told = []
    monkeypatch.setattr(
        invitations,
        "send_cancellation",
        lambda event, guests: told.append([g.email for g in guests]),
    )

    app.ok(op("event.delete", event=event.id))

    assert not Event.objects.exists()
    assert told == [["ana@example.com"]]


def test_deleting_an_event_already_gone_is_fine(app):
    result = app.ok(op("event.delete", event=987654))

    assert result["ok"] is True


def test_one_occurrence_is_deleted(app):
    first, second, third = weekly(app)[:3]

    app.ok(op("event.delete", event=second.id))

    assert not Event.objects.filter(pk=second.pk).exists()
    assert Event.objects.filter(pk__in=[first.pk, third.pk]).count() == 2


def test_this_and_following_ends_the_series(app):
    first, second, third = weekly(app)[:3]

    app.ok(op("event.delete", event=second.id, scope="following"))

    assert list(Event.objects.values_list("pk", flat=True)) == [first.pk]
    first.refresh_from_db()
    assert first.series.until == second.date - timedelta(days=1)


# --- notifications -----------------------------------------------------------


def reminders_of(event):
    return sorted(
        (r.channel, r.amount, r.unit, r.time)
        for r in EventReminder.objects.filter(event=event)
    )


def test_notifications_are_set(app, user):
    event = make(user, start_time=time(9, 0), end_time=time(10, 0))

    app.ok(
        op(
            "event.set_reminders",
            event=event.id,
            reminders=[
                {"channel": "ntfy", "amount": 30, "unit": "minutes"},
                {"amount": 1, "unit": "days"},
            ],
        )
    )

    # Left out, the channel is the user's own in Settings
    assert reminders_of(event) == [
        ("email", 1, "days", None),
        ("ntfy", 30, "minutes", None),
    ]


def test_a_notification_already_there_is_kept_as_it_is(app, user):
    event = make(user, start_time=time(9, 0), end_time=time(10, 0))
    sent_for = timezone.now()
    kept = EventReminder.objects.create(
        event=event, channel="email", amount=30, unit="minutes", sent_for=sent_for
    )
    EventReminder.objects.create(event=event, channel="email", amount=2, unit="hours")

    app.ok(
        op(
            "event.set_reminders",
            event=event.id,
            reminders=[
                {"channel": "email", "amount": 30, "unit": "minutes"},
                {"channel": "home", "amount": 1, "unit": "days"},
            ],
        )
    )

    assert reminders_of(event) == [
        ("email", 30, "minutes", None),
        ("home", 1, "days", None),
    ]
    kept.refresh_from_db()
    assert kept.sent_for == sent_for


def test_an_all_day_events_notification_counts_in_days(app, user):
    event = make(user)

    [result] = app.send(
        op(
            "event.set_reminders",
            event=event.id,
            reminders=[{"channel": "email", "amount": 30, "unit": "minutes"}],
        )
    )
    app.ok(
        op(
            "event.set_reminders",
            event=event.id,
            reminders=[{"channel": "email", "amount": 1, "unit": "days"}],
        )
    )

    assert result["error"] == "invalid" and "days or weeks" in result["message"]
    assert reminders_of(event) == [("email", 1, "days", time(9, 0))]


def test_the_phone_app_is_not_a_channel_for_an_event(app, user):
    event = make(user)

    [result] = app.send(
        op(
            "event.set_reminders",
            event=event.id,
            reminders=[{"channel": "app", "amount": 1, "unit": "days"}],
        )
    )

    assert result["error"] == "invalid" and "channel" in result["message"]
    assert not EventReminder.objects.exists()


def test_a_repeating_events_notification_reaches_the_later_occurrences(app):
    first, second, third = weekly(app)[:3]
    wanted = [{"channel": "email", "amount": 1, "unit": "days", "time": "08:00"}]

    app.ok(op("event.set_reminders", event=second.id, reminders=wanted))

    assert reminders_of(first) == []
    assert reminders_of(second) == reminders_of(third)
    assert reminders_of(third) == [("email", 1, "days", time(8, 0))]

    app.ok(op("event.set_reminders", event=second.id, reminders=[]))

    assert reminders_of(second) == reminders_of(third) == []


# --- Google Calendar ---------------------------------------------------------


@pytest.fixture
def pushed(monkeypatch):
    """The events handed to the push to Google, which the fixture stands
    in for."""
    seen = []
    monkeypatch.setattr(
        op_types.calendar_sync, "push_event", lambda event: seen.append(event.pk)
    )
    return seen


def test_the_copy_to_google_waits_for_the_op_to_commit(
    app, user, pushed, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        event = create(app)
        assert pushed == []

    assert len(callbacks) == 1
    assert pushed == [event.pk]

    with django_capture_on_commit_callbacks(execute=True):
        app.ok(op("event.update", event=event.id, fields={"title": "Dentist, moved"}))

    assert pushed == [event.pk, event.pk]


def test_an_op_refused_copies_nothing_to_google(
    app, pushed, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        app.send(op("event.create", fields={"title": "Tea", "date": iso(DAY)}))

    assert pushed == []


def test_a_deleted_event_leaves_google_after_the_op_commits(
    app, user, monkeypatch, django_capture_on_commit_callbacks
):
    user.calendar_sync = True
    user.google_credentials = '{"token": "x"}'
    user.save()
    event = make(user, google_id="google-1")
    removed = []
    monkeypatch.setattr(
        op_types.calendar_sync.google,
        "delete_event_by_id",
        lambda user, google_id: removed.append(google_id) or True,
    )

    with django_capture_on_commit_callbacks(execute=True):
        app.ok(op("event.delete", event=event.id))
        # queued with the delete, in case Google cannot be reached
        assert PendingGoogleDeletion.objects.filter(google_id="google-1").exists()

    assert removed == ["google-1"]
    assert not PendingGoogleDeletion.objects.exists()


def test_a_delete_google_refuses_stays_queued(
    app, user, monkeypatch, django_capture_on_commit_callbacks
):
    user.calendar_sync = True
    user.google_credentials = '{"token": "x"}'
    user.save()
    event = make(user, google_id="google-1")
    monkeypatch.setattr(
        op_types.calendar_sync.google,
        "delete_event_by_id",
        lambda user, google_id: False,
    )

    with django_capture_on_commit_callbacks(execute=True):
        app.ok(op("event.delete", event=event.id))

    assert not Event.objects.exists()
    assert PendingGoogleDeletion.objects.filter(google_id="google-1").exists()
