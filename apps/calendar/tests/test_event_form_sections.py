"""The event dialog is a set of sections that share a name, so one is open
at a time: Event, what nearly every event needs; More options, the fields
seldom filled; and on an edit Notifications and Guests. A folded section
says what it holds."""

import pytest
from django.urls import reverse

from apps.calendar.forms import EventForm
from apps.calendar.models import EventReminder

pytestmark = pytest.mark.django_db

OPEN = "open data-open"


def _names(fields):
    return [field.name for field in fields]


def test_a_new_event_opens_on_event_with_the_rest_folded(client):
    form = EventForm()
    assert _names(form.main_fields) == ["description", "date", "start_time", "end_time"]
    assert _names(form.more_fields) == [
        "end_date",
        "location",
        "meeting_url",
        "details",
    ]
    assert not form.more_open
    assert form.more_summary == ""

    html = client.get(reverse("calendar:add")).content.decode()
    assert html.count('name="event-sections"') == 2
    assert html.count(OPEN) == 1
    assert "form-more-hint" not in html
    # Every field is still in the form, the repeat ones under More options
    for name in ("description", "date", "end_date", "location", "repeat", "ends"):
        assert html.count(f'name="{name}"') == 1


def test_the_edit_dialog_has_four_sections_and_one_open(client, event):
    html = client.get(reverse("calendar:edit", args=[event.id])).content.decode()

    assert html.count('name="event-sections"') == 4
    assert html.count(OPEN) == 1
    assert '<details id="reminders"' in html
    assert '<details id="guests"' in html


def test_folded_more_options_says_what_it_holds(client, event):
    event.location = "Courtroom 4"
    event.save()

    form = EventForm(instance=event)
    assert not form.more_open
    assert form.more_summary == "Location"
    html = client.get(reverse("calendar:edit", args=[event.id])).content.decode()
    assert '<span class="form-more-hint">Location</span>' in html


def test_folded_more_options_says_an_event_repeats():
    form = EventForm(initial={"repeat": "weekly"})
    assert form.more_summary == "Repeat"


def test_more_options_opens_on_an_error_inside_it():
    form = EventForm(
        {
            "description": "Hearing on motion",
            "date": "2030-03-04",
            "end_date": "2030-03-01",
        }
    )
    assert not form.is_valid()
    assert form.more_open


def test_event_stays_open_when_an_error_is_in_it():
    form = EventForm(
        {"description": "Hi", "date": "2030-03-04", "end_date": "2030-03-01"}
    )
    assert not form.is_valid()
    assert not form.more_open


def test_a_changed_section_comes_back_open(client, event):
    response = client.post(
        reverse("calendar:reminder-add", args=[event.id]),
        {"amount": 1, "unit": "days", "time": "09:00"},
    )
    html = response.content.decode()
    assert OPEN in html
    assert '<span class="form-more-hint">1</span>' in html

    reminder = EventReminder.objects.get(event=event)
    response = client.post(
        reverse("calendar:reminder-delete", args=[event.id, reminder.id])
    )
    html = response.content.decode()
    assert OPEN in html
    assert "form-more-hint" not in html


def test_notifications_stay_folded_when_the_date_or_time_changes(client, event):
    response = client.get(
        reverse("calendar:reminders", args=[event.id]),
        {"date": "2030-03-04", "start_time": "10:00"},
    )
    assert OPEN not in response.content.decode()
