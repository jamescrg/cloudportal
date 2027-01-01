"""Fastmail's calendar for one user's events, both ways, over CalDAV
(apps.calendar.caldav). It stands where Google Calendar does in
apps.calendar.sync, which sends an event to one or the other, never both.

The account is the one connected in Settings: a username and an app
password, and the calendars chosen there. Fastmail may show several (its
own, and ones it brings in from elsewhere); each chosen is synced, and an
event made here goes to the first, the main one. An event's place on Fastmail is
kept in the fields Google's id and sync time are (Event.google_id,
google_synced_at): the name of its file in the calendar, and for one
occurrence of an event that repeats there, the occurrence after a #
("abc.ics#20270104T231500Z").

Sent up: an event made here is a new file. A change to one that came from
Fastmail is written into its file in place, so its guests, alarms and the
rest stay as they were; a change to one occurrence of a repeating event
becomes that occurrence's exception in the file, and a delete of one an
excluded date.

Brought down: the calendar is listed, and each file whose etag has changed
since the last look is read again. An event that repeats there is laid out
as its occurrences for the year ahead (recurrence.HORIZON), each an event
here, and laid out again once a day as the year moves on. A file gone from
Fastmail takes its events here with it, unless one has a change not yet
sent, which is kept and cut loose, as with Google.
"""

import functools
import json
import uuid
from datetime import datetime, timedelta
from logging import getLogger
from zoneinfo import ZoneInfo

import recurring_ical_events
from django.conf import settings
from django.db.models import F, Q
from django.utils import timezone
from icalendar import Calendar as ICalendar, Event as VEvent

from apps.calendar import caldav, invitations, meetings
from apps.calendar.events import fit_description
from apps.calendar.google import _detach, _has_unpushed_edits

logger = getLogger(__name__)

SERVER = "https://caldav.fastmail.com"
PRODID = "-//Cloud Portal//Calendar//EN"
UTC = ZoneInfo("UTC")
FASTMAIL = "fastmail"


def best_effort(default):
    """As with Google: the sync is a side effect, and a failure (a changed
    password, the network, a file changed under us) must never block the
    local save. It is logged and ``default`` returned; what was not sent
    stays unsent and the next sync tries again."""

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception:
                logger.exception("Fastmail calendar %s failed; continuing", fn.__name__)
                return default

        return wrapper

    return decorator


# --- the account -------------------------------------------------------------


def credentials(user):
    """The connected account: username, password and calendars, each the
    url and name of one chosen, the main one first; empty when none is
    connected."""
    try:
        found = json.loads(user.fastmail_credentials or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def is_connected(user):
    return bool(calendar_urls(user))


def check_credentials(user):
    """Whether the user's events sync with Fastmail: sync is turned on in
    Settings, Fastmail is the calendar chosen, and an account is connected."""
    return bool(
        settings.CALENDAR_SYNC
        and user.calendar_sync
        and user.calendar_sync_with == FASTMAIL
        and is_connected(user)
    )


def find_calendars(username, password):
    """The calendars of an account, for Settings to choose among. Raises
    caldav.Unauthorized for a password not taken."""
    return caldav.discover(SERVER, username, password)


def calendar_urls(user):
    """The chosen calendars' addresses, the main one first."""
    chosen = credentials(user).get("calendars") or []
    return [c["url"] for c in chosen if isinstance(c, dict) and c.get("url")]


def _calendar(user, url=None):
    """One of the chosen calendars: the main one unless another is named."""
    found = credentials(user)
    return caldav.Calendar(
        url or calendar_urls(user)[0], found["username"], found["password"]
    )


def _home(user, name):
    """The calendar a file is in, as the last look at each found it; the
    main one for a file not seen yet."""
    held = _state(user).resources.get("etags", {})
    chosen = calendar_urls(user)
    for url in chosen:
        if name in held.get(url, {}):
            return url
    return chosen[0]


def _state(user):
    from apps.calendar.models import CalendarSyncState

    return CalendarSyncState.objects.get_or_create(user=user)[0]


def _remember(user, url, name, etag):
    """Note the etag a file has after it was written here, so the next look
    at its calendar does not take the change for Fastmail's. Before the
    first look there is nothing to note it in, and that look reads it."""
    state = _state(user)
    held = state.resources.get("etags", {})
    if url in held:
        held[url][name] = etag
        state.save(update_fields=["resources", "last_sync_at"])


def _forget(user, url, name):
    state = _state(user)
    held = state.resources.get("etags", {})
    if name in held.get(url, {}):
        del held[url][name]
        state.save(update_fields=["resources", "last_sync_at"])


# --- an event's place on Fastmail ----------------------------------------------


def _split(remote_id):
    """(the file's name, the occurrence or None) of an event's place."""
    name, _, occurrence = (remote_id or "").partition("#")
    return name, occurrence or None


def _occurrence_id(value):
    """An occurrence's start, as its id: the moment in UTC, the date of an
    all-day one, or the clock time of one in no zone."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.strftime("%Y%m%dT%H%M%S")
        return value.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return value.strftime("%Y%m%d")


def _occurrence_value(occurrence, like):
    """An occurrence id back as a start, of the kind the repeating event's
    own start is (``like``): a date, or a time in its zone or in none."""
    if len(occurrence) == 8:
        return datetime.strptime(occurrence, "%Y%m%d").date()
    if occurrence.endswith("Z"):
        moment = datetime.strptime(occurrence, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        zone = like.tzinfo if isinstance(like, datetime) else None
        return moment.astimezone(zone) if zone else moment
    return datetime.strptime(occurrence, "%Y%m%dT%H%M%S")


def _events_in(calendar):
    return [c for c in calendar.walk("VEVENT")]


def _master(calendar):
    """The event a file is of: the one that is no occurrence's exception."""
    for vevent in _events_in(calendar):
        if vevent.get("RECURRENCE-ID") is None:
            return vevent
    return None


def _exception(calendar, occurrence):
    for vevent in _events_in(calendar):
        marked = vevent.get("RECURRENCE-ID")
        if marked is not None and _occurrence_id(marked.dt) == occurrence:
            return vevent
    return None


# --- sending up --------------------------------------------------------------


def _put(vevent, name, value):
    if name in vevent:
        del vevent[name]
    if value not in (None, ""):
        vevent.add(name, value)


def _fill(vevent, event):
    """Write the event over a VEVENT, leaving whatever else it holds."""
    _put(vevent, "summary", event.description or "Untitled")
    if event.start_time:
        # A moment, given in UTC, which every calendar reads
        start = event.start_at
        end = event.end_at or start + timedelta(hours=1)
        _put(vevent, "dtstart", start.astimezone(UTC))
        _put(vevent, "dtend", end.astimezone(UTC))
    else:
        # All-day: the iCalendar end is the day after the last day
        _put(vevent, "dtstart", event.date)
        _put(vevent, "dtend", event.last_date + timedelta(days=1))
    _put(vevent, "duration", None)
    # The place, or the meeting's link when it has none; the link and the
    # details as the text (see meetings.meeting_text)
    _put(vevent, "location", event.location or event.meeting_url)
    _put(vevent, "description", meetings.meeting_text(event))
    _put(vevent, "url", event.meeting_url)
    now = datetime.now(UTC)
    _put(vevent, "last-modified", now)
    _put(vevent, "dtstamp", now)


@best_effort(default=None)
def add_event(event):
    """Make the event's file on Fastmail. Returns its place there."""
    calendar = ICalendar()
    calendar.add("prodid", PRODID)
    calendar.add("version", "2.0")
    vevent = VEvent()
    # An event that came of a forwarded invitation keeps the invitation's
    # UID, so Fastmail knows it for the same one
    vevent.add("uid", event.ical_uid or f"{uuid.uuid4()}@cloudportal")
    _fill(vevent, event)
    calendar.add_component(vevent)

    name = f"{uuid.uuid4()}.ics"
    remote = _calendar(event.user)
    etag = remote.put(name, calendar.to_ical().decode())
    _remember(event.user, remote.url, name, etag)
    return name


@best_effort(default=False)
def edit_event(event):
    """Write the event into its file on Fastmail, in place. False when the
    file is gone or has changed since it was read: the next look at the
    calendar settles which."""
    name, occurrence = _split(event.google_id)
    remote = _calendar(event.user, _home(event.user, name))
    read = remote.get(name)
    if read is None:
        return False
    etag, text = read
    calendar = ICalendar.from_ical(text)

    if occurrence is None:
        vevent = _master(calendar)
        if vevent is None:
            return False
    else:
        vevent = _exception(calendar, occurrence)
        if vevent is None:
            master = _master(calendar)
            if master is None:
                return False
            # This occurrence's exception: the repeating event's own UID,
            # and the start it would have had
            vevent = VEvent()
            vevent.add("uid", str(master.get("UID")))
            vevent.add(
                "recurrence-id", _occurrence_value(occurrence, master["DTSTART"].dt)
            )
            calendar.add_component(vevent)
    _fill(vevent, event)

    etag = remote.put(name, calendar.to_ical().decode(), etag)
    _remember(event.user, remote.url, name, etag)
    return True


@best_effort(default=False)
def delete_event_by_id(user, remote_id):
    """Take an event off Fastmail: its file, or for one occurrence of a
    repeating event, that occurrence (an excluded date). True when it is
    gone, or was already."""
    name, occurrence = _split(remote_id)
    remote = _calendar(user, _home(user, name))
    if occurrence is None:
        remote.delete(name)
        _forget(user, remote.url, name)
        return True

    read = remote.get(name)
    if read is None:
        return True
    etag, text = read
    calendar = ICalendar.from_ical(text)
    exception = _exception(calendar, occurrence)
    if exception is not None:
        calendar.subcomponents.remove(exception)
    master = _master(calendar)
    if master is not None:
        master.add("exdate", _occurrence_value(occurrence, master["DTSTART"].dt))
    elif not _events_in(calendar):
        remote.delete(name)
        _forget(user, remote.url, name)
        return True
    etag = remote.put(name, calendar.to_ical().decode(), etag)
    _remember(user, remote.url, name, etag)
    return True


def delete_event(event):
    return delete_event_by_id(event.user, event.google_id)


# --- bringing down -----------------------------------------------------------


def _is_repeating(vevent):
    return vevent.get("RRULE") is not None or vevent.get("RDATE") is not None


def _fields(vevent, zone):
    """A VEVENT as an event's fields here, read in the zone."""
    from apps.calendar.models import Event

    day, end_date, start_time, end_time = invitations.vevent_times(vevent, zone)
    url, location, details = meetings.invitation_meeting(vevent)
    # the "Join:" line written first in the text when the event went up
    details = meetings.split_join_line(details)[1]

    def limit(name):
        return Event._meta.get_field(name).max_length

    fields = {
        "date": day,
        "end_date": end_date,
        "start_time": start_time,
        "end_time": end_time,
        "description": fit_description(
            str(vevent.get("SUMMARY", "") or "").strip() or "Untitled"
        ),
        "location": location[: limit("location")] or None,
        "meeting_url": url if len(url) <= limit("meeting_url") else "",
        "details": details,
    }
    if start_time:
        fields["time_zone"] = zone
    return fields


def _drop(events):
    """Fastmail no longer has these: they go here too, except one with a
    change not yet sent, which is kept and cut loose. Returns the counts."""
    counts = {"deleted": 0, "detached": 0}
    for event in events:
        if _has_unpushed_edits(event):
            _detach(event)
            counts["detached"] += 1
        else:
            event.delete()
            counts["deleted"] += 1
    return counts


def _apply(user, remote_id, vevent, zone, fresh):
    """Make or change the event here that is at this place on Fastmail.
    ``fresh`` is the first look at the calendar, which takes on only what
    is today or later. Returns what was done."""
    from apps.calendar.models import Event, PendingGoogleDeletion

    if len(remote_id) > Event._meta.get_field("google_id").max_length:
        logger.warning("A Fastmail event's name is too long to keep; skipped")
        return "skipped"
    fields = _fields(vevent, zone)

    local = Event.objects.filter(user=user, google_id=remote_id).first()
    if local is not None:
        # Local wins: a change made here and not yet sent is not written
        # over; the next reconcile sends it up
        if _has_unpushed_edits(local):
            return "skipped"
        for name, value in fields.items():
            setattr(local, name, value)
        local.save()
        Event.objects.filter(pk=local.pk).update(google_synced_at=F("updated_at"))
        return "updated"

    # deleted here, its removal from Fastmail still queued
    if PendingGoogleDeletion.objects.filter(user=user, google_id=remote_id).exists():
        return "skipped"

    uid = str(vevent.get("UID", "") or "").strip()
    whole = "#" not in remote_id
    if whole and uid:
        # The same invitation, already here from a forward: the two are
        # joined, and the one here goes up into Fastmail's file in place
        known = (
            Event.objects.filter(user=user, ical_uid=uid, google_synced_at=None)
            .filter(Q(google_id=None) | Q(google_id=""))
            .first()
        )
        if known is not None:
            Event.objects.filter(pk=known.pk).update(google_id=remote_id)
            return "linked"

    if fresh and (fields["end_date"] or fields["date"]) < timezone.localdate():
        return "skipped"

    name, email = meetings.invitation_organizer(vevent)
    organizer_limit = Event._meta.get_field("organizer_name").max_length
    email_limit = Event._meta.get_field("organizer_email").max_length
    created = Event.objects.create(
        user=user,
        google_id=remote_id,
        ical_uid=(uid[:255] or None) if whole else None,
        organizer_name=name[:organizer_limit],
        organizer_email=email if len(email) <= email_limit else "",
        **{"time_zone": zone, **fields},
    )
    # What came down is in step by definition
    Event.objects.filter(pk=created.pk).update(google_synced_at=F("updated_at"))
    return "created"


def _read_file(user, name, text, zone, fresh, today, counts):
    """Bring one of the calendar's files down. Returns whether it is of an
    event that repeats."""
    from apps.calendar.models import Event
    from apps.calendar.recurrence import HORIZON

    calendar = ICalendar.from_ical(text)
    vevents = _events_in(calendar)
    if not vevents:
        # a task, or something else that is no event
        return False
    mine = Event.objects.filter(user=user)
    master = _master(calendar)
    repeating = master is None or _is_repeating(master)

    def tally(result):
        counts[result] = counts.get(result, 0) + 1

    if not repeating:
        # once a repeating event, perhaps: its occurrences go
        for key, n in _drop(mine.filter(google_id__startswith=name + "#")).items():
            counts[key] += n
        if str(master.get("STATUS", "")).upper() == "CANCELLED":
            for key, n in _drop(mine.filter(google_id=name)).items():
                counts[key] += n
        else:
            tally(_apply(user, name, master, zone, fresh))
        return False

    for key, n in _drop(mine.filter(google_id=name)).items():
        counts[key] += n
    seen = set()
    occurrences = recurring_ical_events.of(calendar).between(today, today + HORIZON)
    for vevent in occurrences:
        if str(vevent.get("STATUS", "")).upper() == "CANCELLED":
            continue
        marked = vevent.get("RECURRENCE-ID") or vevent["DTSTART"]
        remote_id = f"{name}#{_occurrence_id(marked.dt)}"
        seen.add(remote_id)
        tally(_apply(user, remote_id, vevent, zone, fresh))
    # an occurrence from today on that the file no longer gives
    gone = (
        mine.filter(google_id__startswith=name + "#", date__gte=today)
        .exclude(google_id__in=seen)
        .order_by("date")
    )
    for key, n in _drop(gone).items():
        counts[key] += n
    return True


def _gone(user, name, counts):
    """A file gone from Fastmail takes its events here with it."""
    from apps.calendar.models import Event

    mine = Event.objects.filter(user=user)
    gone = mine.filter(Q(google_id=name) | Q(google_id__startswith=name + "#"))
    for key, n in _drop(gone).items():
        counts[key] += n


def _sync_calendar(user, url, resources, zone, today, counts):
    """Bring one calendar's changes down, and note in ``resources`` what
    it holds now."""
    remote = _calendar(user, url)
    held = resources.setdefault("etags", {})
    fresh = url not in held
    known = held.get(url, {})
    repeating = set(resources.setdefault("repeating", {}).get(url, []))

    listing = remote.list()
    if known and not listing:
        # every event gone at once is likelier a fault than the truth, and
        # believing it would delete them all here
        raise caldav.CalDAVError("Fastmail listed an empty calendar; nothing changed")

    changed = [name for name, etag in listing.items() if known.get(name) != etag]
    # the repeating events are laid out again once a day, as the year ahead
    # moves on
    if resources.get("laid_out") != today.isoformat():
        changed += [n for n in repeating if n in listing and n not in changed]

    etags = {name: etag for name, etag in known.items() if name in listing}
    # The files whose events began on Fastmail and were made here by a
    # look at it: the only ones a calendar takes with it when it is no
    # longer chosen (drop_calendars)
    pulled = set(resources.setdefault("pulled", {}).get(url, []))
    for name, (etag, text) in remote.get_many(changed).items():
        made = counts["created"]
        try:
            if _read_file(user, name, text, zone, fresh, today, counts):
                repeating.add(name)
            else:
                repeating.discard(name)
        except Exception:
            # left at its old etag, so the next look tries it again
            logger.exception("A Fastmail event could not be read; skipped")
            continue
        finally:
            if counts["created"] > made:
                pulled.add(name)
        etags[name] = listing[name]

    for name in known:
        if name not in listing:
            _gone(user, name, counts)

    held[url] = etags
    resources["repeating"][url] = sorted(repeating & set(listing))
    resources["pulled"][url] = sorted(pulled & set(listing))


def sync_from_fastmail(user):
    """Bring the changes on Fastmail down, a calendar at a time. Conflicts
    go to the change made here, as with Google. A calendar that cannot be
    read is logged and left for the next look; the others still sync.
    Returns the counts, or None when not connected."""
    from apps.calendar.models import is_zone

    if not check_credentials(user):
        return None
    zone = user.time_zone if is_zone(user.time_zone) else settings.TIME_ZONE
    today = timezone.localdate()
    state = _state(user)
    resources = state.resources
    counts = {"created": 0, "updated": 0, "deleted": 0, "detached": 0, "skipped": 0}
    failed = 0
    for url in calendar_urls(user):
        try:
            _sync_calendar(user, url, resources, zone, today, counts)
        except caldav.CalDAVError:
            logger.exception("A Fastmail calendar could not be read")
            failed += 1
    if not failed:
        resources["laid_out"] = today.isoformat()
    state.resources = resources
    state.save()
    logger.info("Fastmail sync for %s: %s", user, counts)
    if failed:
        raise caldav.CalDAVError(f"{failed} Fastmail calendar(s) could not be read")
    return counts


def drop_calendars(user, urls):
    """Stop syncing these calendars. Only what a look at Fastmail brought
    from them goes from here (it stays on Fastmail), except an event with
    a change not yet sent, which is kept and cut loose. An event made here
    and sent to one of them, or here before and joined to its copy there,
    is the user's own: it stays, with no place on Fastmail, so the next
    sync sends it to the main calendar."""
    from apps.calendar.models import Event

    state = _state(user)
    counts = {"deleted": 0, "detached": 0, "kept": 0}
    mine = Event.objects.filter(user=user)
    for url in urls:
        pulled = set(state.resources.get("pulled", {}).pop(url, []))
        for name in state.resources.get("etags", {}).pop(url, {}):
            if name in pulled:
                _gone(user, name, counts)
            else:
                counts["kept"] += mine.filter(
                    Q(google_id=name) | Q(google_id__startswith=name + "#")
                ).update(google_id=None, google_synced_at=None)
        state.resources.get("repeating", {}).pop(url, None)
    state.save()
    return counts
