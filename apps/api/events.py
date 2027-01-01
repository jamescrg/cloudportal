"""GET /api/v1/calendar: the user's calendar between two days, for the
Android app's calendar.

Where the tasks are sent as what changed since a cursor (apps.api.sync),
the calendar is sent as a window: every event of the user's that touches
the days asked for, as stored. The app keeps what it is sent and puts
this answer in the place of what it held for those days, so an event
deleted, moved out of the window, or made by a repeat, by Google's sync
or by a forwarded invitation needs no record of its own to reach the
phone. The answer carries a digest of itself; an app that sends the one
it has (have=) is told only that nothing has changed.

An event is sent in its own time zone, date and times as kept, and the
app shows it where the phone is, as the site's grid shows it where the
browser is. "Touches" is by those kept days on both sides: an event from
its date to its last day.

With the events go what the site's calendar lays over them: the US
federal holidays in the window, and, when asked for (kosmos=1) by a user
who has Kosmos connected, their Kosmos events. The user's open tasks are
already on the phone.
"""

import hashlib
import json
from datetime import timedelta

import requests
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.api.sync import day, hhmm, repeat_data, timestamp
from apps.calendar import holidays, invitations, kosmos, recurrence
from apps.calendar.models import Event, EventReminder

# The most days one request may ask for: the app's own window is about
# fifteen months
MAX_DAYS = 800
DEFAULT_BEFORE = timedelta(days=31)
DEFAULT_AFTER = timedelta(days=62)


def touching(user, first, last):
    """The user's events with a day in first..last, as kept."""
    return Event.objects.filter(user=user, date__lte=last).filter(
        Q(end_date__gte=first) | Q(end_date=None, date__gte=first)
    )


def reminder_data(reminder, event):
    # A time of day only for an all-day event; a timed one counts back
    # from its start
    return {
        "id": reminder.id,
        "channel": reminder.channel,
        "amount": reminder.amount,
        "unit": reminder.unit,
        "time": None if event.start_time else hhmm(reminder.time),
    }


def guest_data(guest):
    return {
        "name": guest.name,
        "email": guest.email,
        "status": guest.status,
        "answer": guest.get_status_display(),
    }


def event_data(event):
    series = event.series
    return {
        "id": event.id,
        "title": event.description,
        "date": day(event.date),
        "end_date": day(event.end_date),
        "start_time": hhmm(event.start_time),
        "end_time": hhmm(event.end_time),
        "time_zone": event.time_zone,
        "location": event.location or "",
        "meeting_url": event.meeting_url,
        "details": event.details,
        "organizer_name": event.organizer_name,
        "organizer_email": event.organizer_email,
        # The repeating event it is an occurrence of, with the rule as the
        # site's event form has it and in words
        "series_id": event.series_id,
        "repeat": repeat_data(series.rule) if series else None,
        "repeat_summary": series.summary if series else "",
        "reminders": [reminder_data(r, event) for r in event.reminders.all()],
        "guests": [guest_data(g) for g in event.guests.all()],
        "detached_from_google": event.detached_from_google,
        "created_at": timestamp(event.created_at),
        "updated_at": timestamp(event.updated_at),
    }


def holiday_data(first, last):
    return [
        {"date": day(date), "name": name} for date, name in holidays.days(first, last)
    ]


def kosmos_data(user, first, last):
    """The user's Kosmos events in the window, as Kosmos sends them with
    the zone they are in, or None when Kosmos cannot be reached: the app
    then keeps the ones it has."""
    try:
        data = kosmos.fetch(user, first, last)
    except (requests.RequestException, ValueError):
        return None
    zone = data.get("time_zone") or settings.TIME_ZONE
    events = []
    for row in data["events"]:
        if not isinstance(row, dict) or "id" not in row or not row.get("date"):
            continue
        events.append(
            {
                "id": str(row["id"]),
                "title": row.get("title") or "Untitled",
                "date": str(row["date"])[:10],
                "start_time": (row.get("start_time") or "")[:5] or None,
                "end_time": (row.get("end_time") or "")[:5] or None,
                "time_zone": zone,
                "location": row.get("location") or "",
                "matter": row.get("matter") or "",
                "url": row.get("url") or "",
            }
        )
    return events


def reminder_channels(user):
    """The ways an event's notification may go, as the event dialog offers
    them (apps.common.forms.ReminderFormBase): Push once ntfy is set up."""
    choices = EventReminder._meta.get_field("channel").choices
    return [value for value, _ in choices if value != "ntfy" or user.ntfy_topic]


def default_channel(user):
    """The channel a new event notification starts on: the user's choice in
    Settings, or email where that is the phone app, which shows tasks'
    notifications only."""
    channels = reminder_channels(user)
    return user.notify_by if user.notify_by in channels else "email"


def default_window(user):
    today = timezone.localdate()
    return today - DEFAULT_BEFORE, today + DEFAULT_AFTER


def window(user, first, last, with_kosmos=False, have=None):
    """The answer to GET /calendar for first..last, or, when the app has
    the same answer already (its digest is ``have``), word that it does."""
    # Repeating events are made a year ahead; a look further out makes the
    # occurrences it needs
    recurrence.extend_for(user, last)
    events = (
        touching(user, first, last)
        .select_related("series")
        .prefetch_related("reminders", "guests")
        .order_by("date", "start_time", "id")
    )
    connected = kosmos.connected(user)
    answer = {
        "start": day(first),
        "end": day(last),
        "events": [event_data(event) for event in events],
        "holidays": holiday_data(first, last),
        "kosmos_connected": connected,
        # None: not asked for, not connected, or not reached
        "kosmos": kosmos_data(user, first, last) if with_kosmos and connected else None,
        "channels": reminder_channels(user),
        "notify_by": default_channel(user),
        "can_invite": invitations.can_invite(user),
    }
    digest = hashlib.sha256(
        json.dumps(answer, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if have and have == digest:
        return {
            "start": answer["start"],
            "end": answer["end"],
            "digest": digest,
            "unchanged": True,
        }
    return answer | {"digest": digest, "unchanged": False}
