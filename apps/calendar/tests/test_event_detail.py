"""An event opens to read: when and where it is, the meeting link to
join, the details with their links live, and Edit to change it."""

from datetime import date, time

import pytest
from django.urls import reverse

from apps.calendar import meetings
from apps.calendar.models import Event, EventGuest

pytestmark = pytest.mark.django_db

TEAMS = "https://teams.microsoft.com/l/meetup-join/19%3ameeting_abc/0?context=%7b%7d"


def _event(user, **fields):
    fields = {"date": date(2027, 3, 15), "description": "Board meeting"} | fields
    return Event.objects.create(user=user, **fields)


def _open(client, event):
    response = client.get(reverse("calendar:detail", args=[event.id]))
    assert response.status_code == 200
    return response.content.decode()


def test_the_event_opens_to_read_with_its_meeting_to_join(client, user):
    event = _event(
        user,
        start_time=time(18, 15),
        end_time=time(21),
        location="12 Main St, Atlanta",
        meeting_url=TEAMS,
        details="Passcode: 1234\nAgenda: https://example.org/agenda",
        organizer_name="The School",
        organizer_email="office@school.example",
    )
    EventGuest.objects.create(event=event, email="ann@example.org", status="accepted")

    page = _open(client, event)

    assert "Board meeting" in page
    assert "Monday, March 15, 2027" in page
    assert "6:15 PM" in page and "9:00 PM" in page
    assert "Join Meeting</a>" in page
    assert page.count('target="_blank"') >= 4
    assert "teams.microsoft.com</a>" in page
    assert "maps/search/?api=1&amp;query=12+Main+St%2C+Atlanta" in page
    assert 'href="https://example.org/agenda"' in page
    assert "Organizer · office@school.example" in page
    assert "ann@example.org" in page and "Accepted" in page
    # it is read here, and changed from the form
    assert "<form" not in page
    assert reverse("calendar:edit", args=[event.id]) in page


def test_an_all_day_event_with_nothing_more_says_so(client, user):
    page = _open(client, _event(user))

    assert "All day" in page
    assert "Join Meeting" not in page
    assert "icon-map-pin" not in page and "icon-text" not in page


def test_what_the_details_hold_is_shown_as_text(client, user):
    page = _open(client, _event(user, details="<script>alert(1)</script>"))

    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_one_of_a_series_is_deleted_from_the_form(client, user):
    from apps.calendar import recurrence

    event = _event(user, description="Class")
    recurrence.start_series(
        event, recurrence.rule_for("weekly", 1, ["0"], event.date), today=event.date
    )
    event.refresh_from_db()
    series = event.series

    page = _open(client, event)

    assert reverse("calendar:delete", args=[event.id]) not in page
    assert series.summary in page


def test_the_form_goes_back_to_the_event(client, user):
    event = _event(user)

    form = client.get(reverse("calendar:edit", args=[event.id])).content.decode()

    assert reverse("calendar:detail", args=[event.id]) in form


def test_the_list_opens_the_event_to_read(client, user):
    event = _event(user, date=date.today())
    client.post(reverse("calendar:view-mode", args=["list"]))

    page = client.get(reverse("calendar:list")).content.decode()

    assert reverse("calendar:detail", args=[event.id]) in page


def test_another_users_event_is_not_shown(client, other_user):
    event = _event(other_user)

    response = client.get(reverse("calendar:detail", args=[event.id]))

    assert response.status_code == 404


def test_a_link_in_the_details_opens_apart_with_its_address_to_hover():
    html = meetings.details_html("Dial https://zoom.us/j/1?pwd=a&b=2\nthen wait")

    assert 'target="_blank" rel="noopener noreferrer"' in html
    assert 'title="https://zoom.us/j/1?pwd=a&amp;b=2"' in html
    assert "<br>" in html


def test_the_host_beside_the_join_button():
    assert meetings.meeting_host("https://www.zoom.us/j/1") == "zoom.us"
    assert meetings.meeting_host("") == ""
