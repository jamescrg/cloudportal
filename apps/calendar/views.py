import json
from datetime import datetime, timedelta
from email.utils import parseaddr
from logging import getLogger

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

import apps.calendar.invitations as invitations
import apps.calendar.recurrence as recurrence
import apps.calendar.sync as sync
from apps.calendar import holidays, kosmos, meetings
from apps.calendar.feed import event_entry, feed_date, task_entry
from apps.calendar.forms import EventForm, GuestForm, ReminderForm
from apps.calendar.models import Event, EventReminder, is_zone
from apps.common.forms import dialog_timing, follow_fields

from .events import (
    PAGINATION_KEY,
    SESSION_KEY,
    SHOW_HOLIDAYS_KEY,
    SHOW_KOSMOS_KEY,
    SHOW_TASKS_KEY,
    TRIGGER_KEY,
    VIEW_MODE_KEY,
    default_end_time,
    feed_filter,
    get_table_data,
    saved_filter,
    show_holidays,
    show_kosmos,
    show_tasks,
    toolbar_context,
    view_mode,
)

logger = getLogger(__name__)


def _event_change_response(sync_result):
    """A 204 + HX-Trigger response for an event change. A failed push to
    Google (the local save still went through — see google.best_effort) is
    logged; reconcile() retries it on the next sync."""
    if sync_result == "failed":
        logger.warning("Event saved, but the push to Google Calendar failed")
    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


def _event_for_user(id, user):
    """The user's event, or 404: another user's event is not theirs to see."""
    return get_object_or_404(Event, pk=id, user=user)


@login_required
def events_index(request):
    """The calendar page, in whichever view (grid or list) was last used."""
    context = toolbar_context(request)
    if view_mode(request) == "list":
        context = get_table_data(request)
    return render(request, "calendar/content.html", context)


@login_required
def events_list(request):
    """The calendar or list partial, by the view saved in the session."""
    if view_mode(request) == "calendar":
        return render(request, "calendar/calendar.html", toolbar_context(request))
    return render(request, "calendar/list.html", get_table_data(request))


@login_required
def events_calendar(request):
    """The calendar partial whatever view the session holds. A phone asks
    for it when the saved view is the list, since the grid's agenda view
    reads better there than the table."""
    return render(request, "calendar/calendar.html", toolbar_context(request))


@login_required
def events_menu(request):
    """The grid's menu items, re-rendered after a change so each reads
    the state it would move to."""
    return render(request, "calendar/menu.html", toolbar_context(request))


@login_required
@require_POST
def events_show_kosmos(request, state):
    """Show the user's Kosmos events on the grid beside their own (they
    start hidden), or
    hide them."""
    if state not in ("on", "off"):
        return HttpResponseBadRequest("Unknown state.")
    request.session[SHOW_KOSMOS_KEY] = state == "on"
    request.session.modified = True
    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


@login_required
@require_POST
def events_show_holidays(request, state):
    """Show US federal holidays on the grid beside the events, or hide
    them."""
    if state not in ("on", "off"):
        return HttpResponseBadRequest("Unknown state.")
    request.session[SHOW_HOLIDAYS_KEY] = state == "on"
    request.session.modified = True
    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


@login_required
@require_POST
def events_show_tasks(request, state):
    """Show the user's open tasks on the grid beside the events, or hide
    them. The grid refetches its events; the menu re-renders itself."""
    if state not in ("on", "off"):
        return HttpResponseBadRequest("Unknown state.")
    request.session[SHOW_TASKS_KEY] = state == "on"
    request.session.modified = True
    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


@login_required
@require_POST
def events_view_mode(request, mode):
    """Switch between the list and the calendar grid."""
    if mode not in ("list", "calendar"):
        return HttpResponseBadRequest("Unknown view.")
    request.session[VIEW_MODE_KEY] = mode
    request.session.modified = True
    return HttpResponse(status=204, headers={"HX-Trigger": "eventsViewChanged"})


def _filter_data_from_post(post):
    """A posted filter form as the session can keep it: one value per key,
    a list where a key was posted more than once, and no CSRF token."""
    return {
        key: values[0] if len(values) == 1 else values
        for key, values in post.lists()
        if key != "csrfmiddlewaretoken"
    }


@login_required
def events_filter(request):
    """Display or apply the event filter."""
    if request.method == "POST":
        request.session[SESSION_KEY] = _filter_data_from_post(request.POST)
        request.session[PAGINATION_KEY] = 1
        request.session.modified = True
        return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})

    filter_data = saved_filter(request)
    order = filter_data.get("order_by", "date")
    if isinstance(order, list):
        order = order[0] if order else "date"
    return render(
        request,
        "calendar/filter.html",
        {"filter_data": filter_data, "sort_value": order},
    )


@login_required
@require_POST
def events_filter_default(request):
    """Clear the event filter to its defaults."""
    request.session.pop(SESSION_KEY, None)
    request.session[PAGINATION_KEY] = 1
    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


@login_required
@require_POST
def events_filter_sort(request, order):
    """Sort the list by a column header click; a second click reverses it."""
    filter_data = saved_filter(request)

    current = filter_data.get("order_by", "")
    if isinstance(current, list):
        current = current[0] if current else ""

    if current == order:
        new_order = f"-{order}"
    else:
        new_order = order

    filter_data["order_by"] = new_order
    request.session[SESSION_KEY] = filter_data
    request.session[PAGINATION_KEY] = 1
    request.session.modified = True

    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


def _initial_from_click(request):
    """The date, and the start time when a time slot was clicked, that the
    calendar asks Add Event to open with. Anything unreadable falls back to
    today with no time."""
    initial = {"date": timezone.localdate()}

    # Only the date part is read, so a full date-time here still lands on
    # the day that was clicked.
    try:
        initial["date"] = datetime.strptime(
            request.GET.get("date", "")[:10], "%Y-%m-%d"
        ).date()
    except ValueError:
        pass

    try:
        initial["start_time"] = datetime.strptime(
            request.GET.get("start_time", "")[:5], "%H:%M"
        ).time()
    except ValueError:
        pass

    return initial


def _save_event(form, user, push=sync.push_event):
    """Save a valid form's event for the user and push it to Google. The
    times were typed where the user is now, so that is the event's zone.
    ``push`` is the step that copies it to Google, which the mobile API
    (apps.api.events) puts off until its own transaction has committed."""
    event = form.save(commit=False)
    event.user = user
    event.time_zone = user.time_zone

    # An event saved with a start and no end runs for an hour
    if event.start_time and not event.end_time:
        event.end_time = default_end_time(event.start_time)

    event.save()
    return push(event)


@login_required
def events_add(request):
    if request.method == "POST":
        form = EventForm(request.POST)
        if form.is_valid():
            result = _save_event(form, request.user)
            rule = form.rule()
            if rule:
                recurrence.start_series(form.instance, rule)
            return _event_change_response(result)
    else:
        initial = _initial_from_click(request)
        # A weekly repeat starts out on the day's own weekday
        initial["weekdays"] = [str(initial["date"].weekday())]
        form = EventForm(initial=initial)

    context = {
        "page": "calendar",
        "edit": False,
        "action": "/calendar/add",
        "sync_on": request.user.calendar_sync,
        "sync_connected": sync.is_connected(request.user),
        "sync_name": sync.remote_name(request.user),
        "form": form,
    }
    return render(request, "calendar/form.html", context)


def _save_occurrence(form, event, series, user, push=sync.push_event):
    """Save an edit to an occurrence of a repeating event.

    "This event" saves the one occurrence. "This and following events" with
    the same rule and the same day carries the edit to the later
    occurrences where they stand, so one moved by hand stays moved and each
    keeps its notifications and its Google event. Any other change to how
    it repeats, or to its day, ends the series the day before this
    occurrence (as it was) and starts a new one from it as saved, the way
    Google Calendar splits a series. Repeat set to none leaves this
    occurrence standing alone.
    """
    original_date = Event.objects.values_list("date", flat=True).get(pk=event.pk)
    rule = form.rule()
    same_rule = rule == recurrence.rule_of(series)
    if form.cleaned_data.get("scope") != "following" and same_rule:
        return _save_event(form, user, push)

    if same_rule and form.cleaned_data["date"] == original_date:
        result = _save_event(form, user, push)
        recurrence.update_following(series, event)
        return result

    result = _save_event(form, user, push)
    recurrence.end_before(series, original_date, keep=event)
    if rule:
        recurrence.start_series(event, rule)
    return result


def save_event_edit(form, event, series, user, before, push=sync.push_event):
    """Save a valid edit form for an event, as the event dialog does: a
    lone event may be given a repeat, an occurrence is saved by its scope,
    and the guests are sent the change. ``before`` is what the guests were
    told (invitations.details), taken before the form was bound. Also used
    by Claude's connector (apps.connector) and the mobile API (apps.api),
    which gives its own ``push``. Returns the Google push's result."""
    if series is None:
        result = _save_event(form, user, push)
        rule = form.rule()
        if rule:
            recurrence.start_series(event, rule)
    else:
        result = _save_occurrence(form, event, series, user, push)
    invitations.after_change(event, before)
    return result


@login_required
def events_detail(request, id):
    """The event to read, as a calendar opens one: when and where it is,
    the meeting link to join, its details with their links live, who is
    invited and what will notify. Edit changes it (events_edit)."""
    event = _event_for_user(id, request.user)
    context = {
        "page": "calendar",
        "event": event,
        "shown": event.in_zone(request.user.time_zone),
        "details_html": meetings.details_html(event.details),
        "map_url": meetings.map_url(event.location) if event.location else "",
        "meeting_host": meetings.meeting_host(event.meeting_url or ""),
        "guests": list(event.guests.all()),
        "reminders": list(event.reminders.all()),
        "sync_name": sync.remote_name(request.user),
    }
    return render(request, "calendar/detail.html", context)


@login_required
def events_edit(request, id):
    event = _event_for_user(id, request.user)
    series = event.series

    if request.method == "POST":
        # what the guests were told, to send again if it changes
        before = invitations.details(event)
        form = EventForm(request.POST, instance=event, series=series)
        if form.is_valid():
            result = save_event_edit(form, event, series, request.user, before)
            return _event_change_response(result)
        # The form comes back with its errors, the notifications following
        # the date and time as posted
        timing = _timing(event, request.POST)
    else:
        timing = None
        # The form opens on the event as seen from where the user is now;
        # saving it re-anchors the same moment to that zone.
        shown = event.in_zone(request.user.time_zone)
        if series is not None:
            initial = vars(shown) | recurrence.form_initial(series)
        else:
            initial = vars(shown) | {"weekdays": [str(shown.date.weekday())]}
        form = EventForm(instance=event, initial=initial, series=series)

    context = (
        {
            "page": "calendar",
            "edit": True,
            "action": f"/calendar/{id}/edit",
            "event": event,
            "sync_on": request.user.calendar_sync,
            "sync_connected": sync.is_connected(request.user),
            "sync_name": sync.remote_name(request.user),
            "form": form,
        }
        | _reminders_context(event, timing)
        | _guests_context(event)
    )
    return render(request, "calendar/form.html", context)


def _guests_context(event, guest_form=None, opened=False):
    """The Guests section of the edit form: who is invited and how they
    answered, and the row that invites one (components/guests.html). A
    user with no forwarding address cannot invite: it is the address the
    answers come back to. ``opened`` is for a section just changed, which
    comes back open; the dialog opens with it folded."""
    guests = list(event.guests.all())
    for guest in guests:
        guest.delete_url = reverse("calendar:guest-delete", args=[event.id, guest.id])
    if invitations.can_invite(event.user):
        form = guest_form or GuestForm(event=event)
        note = ""
    else:
        form = None
        note = "To invite guests, create your calendar address in Settings."
    return {
        "guests": guests,
        "guest_form": form,
        "guest_add_url": reverse("calendar:guest-add", args=[event.id]),
        "guests_note": note,
        "guests_open": opened,
    }


@login_required
@require_POST
def guest_add(request, id):
    """Invite a guest to the event: the invitation goes out at once, and
    the section is re-rendered with them on it."""
    event = _event_for_user(id, request.user)
    form = GuestForm(request.POST, event=event)
    if invitations.can_invite(request.user) and form.is_valid():
        guest = form.save(commit=False)
        guest.event = event
        guest.save()
        if invitations.send_invitation(event, [guest]):
            form = None
        else:
            # Not invited after all: the guest goes, and the user can try
            # again once the mail server answers
            guest.delete()
            form.add_error(
                None,
                "The invitation could not be emailed, so they were not added. "
                "Try again in a little while.",
            )
    return render(
        request, "components/guests.html", _guests_context(event, form, opened=True)
    )


@login_required
@require_http_methods(["POST", "DELETE"])
def guest_delete(request, id, guest_id):
    """Take a guest off the event, telling them the invitation is
    cancelled."""
    event = _event_for_user(id, request.user)
    guest = event.guests.filter(pk=guest_id).first()
    if guest is not None:
        invitations.send_cancellation(event, [guest])
        guest.delete()
    return render(
        request, "components/guests.html", _guests_context(event, opened=True)
    )


def _timing(event, data):
    """Whether the event has a start time as the dialog now has it, when the
    request carries its fields, else as saved: (dated, timed), the first
    always true of an event."""
    return dialog_timing(data, event, "date", "start_time")


def _reminders_context(event, timing=None, reminder_form=None, opened=False):
    """The Notifications section of the edit form: the event's reminders
    and the row that adds one (calendar/reminders.html). The section
    follows the dialog's date and start time: ``timing`` is theirs as
    (dated, timed), or None for the event's as saved. ``opened`` is for a
    section just changed, which comes back open; the dialog opens with it
    folded, and it stays folded when the date or time changes."""
    _, timed = timing or _timing(event, {})
    reminders = list(event.reminders.all())
    for reminder in reminders:
        reminder.delete_url = reverse(
            "calendar:reminder-delete", args=[event.id, reminder.id]
        )
    return {
        "event": event,
        "reminders": reminders,
        "reminder_form": reminder_form or ReminderForm(event=event, timed=timed),
        "reminder_add_url": reverse("calendar:reminder-add", args=[event.id]),
        "reminders_open": opened,
    } | follow_fields(
        reverse("calendar:reminders", args=[event.id]), "id_date", "id_start_time"
    )


@login_required
def reminders_section(request, id):
    """The Notifications section again, for the date and start time the
    dialog now has (a change to either fetches it)."""
    event = _event_for_user(id, request.user)
    context = _reminders_context(event, _timing(event, request.GET))
    return render(request, "calendar/reminders.html", context)


@login_required
@require_POST
def reminder_add(request, id):
    """Add a notification to the event and re-render the section. It is
    measured against the start time the dialog has, so one in minutes goes
    on an event whose time is typed but not yet saved."""
    event = _event_for_user(id, request.user)
    _, timed = timing = _timing(event, request.POST)
    form = ReminderForm(request.POST, event=event, timed=timed)
    if form.is_valid():
        reminder = form.save(commit=False)
        reminder.event = event
        reminder.save()
        # On a repeating event it goes on the later occurrences too
        recurrence.add_reminder(event, reminder)
        form = None
    context = _reminders_context(event, timing, form, opened=True)
    return render(request, "calendar/reminders.html", context)


@login_required
@require_http_methods(["POST", "DELETE"])
def reminder_delete(request, id, reminder_id):
    """Remove a notification from the event and re-render the section."""
    event = _event_for_user(id, request.user)
    reminder = EventReminder.objects.filter(event=event, pk=reminder_id).first()
    if reminder is not None:
        reminder.delete()
        # On a repeating event it leaves the later occurrences too
        recurrence.remove_reminder(event, reminder)
    context = _reminders_context(event, _timing(event, request.POST), opened=True)
    return render(request, "calendar/reminders.html", context)


@login_required
@require_http_methods(["POST", "DELETE"])
def events_delete(request, id):
    event = _event_for_user(id, request.user)

    # An occurrence deleted with "This and following events" ends its series
    # here; the occurrences go off Google through the deletion queue.
    # htmx sends a DELETE's fields in its body, which Django leaves unread
    if request.method == "DELETE":
        fields = QueryDict(request.body)
    else:
        fields = request.POST
    scope = request.GET.get("scope") or fields.get("scope")
    if event.series is not None and scope == "following":
        recurrence.end_before(event.series, event.date)
        return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})

    # The guests hear it is off, then it goes from Google (queuing a retry
    # on failure) before it is deleted here.
    invitations.send_cancellation(event, list(event.guests.all()))
    result = sync.delete_event_remote(event)
    if result == "failed":
        logger.warning("Event deleted, but couldn't remove it from Google Calendar")

    event.delete()

    return HttpResponse(status=204, headers={"HX-Trigger": TRIGGER_KEY})


@login_required
def events_api(request):
    """
    JSON API for FullCalendar event feed.
    Exception to HTMX HTML-only rule: calendar requires JSON.
    """
    start_param = request.GET.get("start")
    end_param = request.GET.get("end")

    # Parse FullCalendar's ISO date parameters
    try:
        if start_param:
            start_date = feed_date(start_param)
        else:
            start_date = timezone.localdate() - timedelta(days=30)

        if end_param:
            end_date = feed_date(end_param)
        else:
            end_date = timezone.localdate() + timedelta(days=60)
    except ValueError:
        return HttpResponseBadRequest("start and end must be ISO dates.")

    # The saved filter (less its period), over this user's events that touch
    # the range: an event over several days counts from its first day to its
    # last, so one that began before the range still shows in it. A day's
    # margin each side covers a timed event whose date reads differently in
    # the grid's zone than in its own.
    first, last = start_date - timedelta(days=1), end_date + timedelta(days=1)
    # Repeating events are made a year ahead; a look further out makes the
    # occurrences it needs
    recurrence.extend_for(request.user, last)
    events = (
        feed_filter(request)
        .qs.filter(date__lte=last)
        .filter(Q(end_date__gte=first) | Q(end_date=None, date__gte=first))
        .select_related("series")
    )

    calendar_events = [event_entry(event) for event in events]

    if show_tasks(request):
        calendar_events.extend(_task_feed(request.user, first, last))
    if show_kosmos(request) and kosmos.connected(request.user):
        calendar_events.extend(kosmos.feed(request.user, first, last))
    if show_holidays(request):
        calendar_events.extend(holidays.feed(first, last))

    return JsonResponse(calendar_events, safe=False)


def _task_feed(user, first, last):
    """The user's open tasks due in the range, as FullCalendar events. A
    task is told from an event by its id prefix and its kind, and may be
    dragged to another day but not stretched."""
    from apps.tasks.models import Task

    tasks = Task.objects.filter(
        user=user,
        status=0,
        archived=False,
        is_recurring=False,
        due_date__gte=first,
        due_date__lte=last,
    )
    return [task_entry(task) for task in tasks]


def _quick_update_changes(body):
    """The date and times a drag or resize asks for, or None when the
    request is not the JSON object of dates and times the calendar sends."""
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None

    changes = {}
    try:
        if "date" in data:
            changes["date"] = datetime.strptime(data["date"], "%Y-%m-%d").date()
        if "end_date" in data:
            changes["end_date"] = (
                datetime.strptime(data["end_date"], "%Y-%m-%d").date()
                if data["end_date"]
                else None
            )
        for field in ("start_time", "end_time"):
            if field in data:
                changes[field] = (
                    datetime.strptime(data[field], "%H:%M:%S").time()
                    if data[field]
                    else None
                )
        # The browser says which zone the dragged-to times are in
        if "time_zone" in data:
            if not is_zone(data["time_zone"]):
                return None
            changes["time_zone"] = data["time_zone"]
    except (ValueError, TypeError):
        return None
    return changes


@login_required
@require_POST
def events_quick_update(request, id):
    """
    Quick update for drag-drop operations.
    Only updates date/time fields.
    """
    event = _event_for_user(id, request.user)

    # Everything is read before anything is set, so a request that cannot
    # be read changes nothing.
    changes = _quick_update_changes(request.body)
    if changes is None:
        return HttpResponseBadRequest("Unreadable date or time.")

    for field, value in changes.items():
        setattr(event, field, value)

    # An end date that adds no days is none; one before the date is refused.
    if event.end_date and event.end_date <= event.date:
        if event.end_date < event.date:
            return HttpResponseBadRequest("End date must be after the date.")
        event.end_date = None

    event.save()

    return _event_change_response(sync.push_event(event))


@csrf_exempt
@require_POST
def calendar_inbound(request):
    """Mailgun's post of a message sent to a user's own forwarding address
    (calendar-<token>@), the older way in, kept for the addresses already
    given out.

    200 takes the message. 406 refuses it for good (Mailgun does not retry
    it): an address or sender that is not a user's, or a message with no
    invitation in it. A post without Mailgun's signature is refused outright.

    A guest's answer to one of the user's own invitations comes to the
    same address, from the guest: it is told apart by its calendar text
    (METHOD:REPLY) and recorded on the guest, whoever sent it.
    """
    if not invitations.signature_is_valid(request.POST):
        return HttpResponse("Bad signature", status=403)

    user = invitations.user_for_recipient(request.POST.get("recipient", ""))
    if user is None:
        logger.info("Forwarded invitation to an unknown address was dropped")
        return HttpResponse("Unknown address", status=406)

    text = invitations.calendar_text(request)
    reply = _guest_reply(text)
    if reply is not None:
        return _record_guest_reply(user, reply)

    sender = parseaddr(request.POST.get("from") or request.POST.get("sender", ""))[1]
    if sender.lower() not in invitations.allowed_senders(user):
        logger.info("Forwarded invitation from %s was dropped", sender)
        return HttpResponse("Sender not allowed", status=406)

    return _post_forwarded(user, text, request.POST.get("subject", ""))


@csrf_exempt
@require_POST
def calendar_inbound_mime(request):
    """Mailgun's post of a raw message sent to the calendar address.

    The address is everyone's, so the message says whose it is: a guest's
    answer by the UID of the invitation it answers, a forwarded invitation
    by its From line, which must be a user's own address or one they list,
    and signed by its own mail provider (DKIM), as Gmail, Proton and
    Outlook sign. 200 takes the message; 406 refuses it for good, as
    calendar_inbound does, and so does mail for any other address, which
    a route posting to several projects can bring. A post without
    Mailgun's signature is refused outright.
    """
    if not invitations.signature_is_valid(request.POST):
        return HttpResponse("Bad signature", status=403)
    if not invitations.is_calendar_address(request.POST.get("recipient", "")):
        logger.info("Mail to an address not the calendar's was dropped")
        return HttpResponse("Unknown address", status=406)
    raw = invitations.raw_message(request)
    if not raw:
        return HttpResponse("No message", status=406)

    message = invitations.parse_message(raw)
    text = invitations.message_calendar_text(message)
    reply = _guest_reply(text)
    if reply is not None:
        event = invitations.event_for_reply(reply)
        if event is None:
            logger.info("A guest's reply (%s) was dropped: missing", reply.email)
            return HttpResponse("No matching invitation", status=406)
        return _record_guest_reply(event.user, reply)

    sender = parseaddr(str(message.get("From", "")))[1]
    user = invitations.user_for_sender(sender)
    if user is None:
        logger.info("Forwarded invitation from %s was dropped", sender)
        return HttpResponse("Sender not allowed", status=406)
    if not invitations.sender_is_signed(message, raw):
        logger.info("Forwarded invitation from %s was dropped: not signed", sender)
        return HttpResponse("Sender not signed", status=406)

    return _post_forwarded(user, text, str(message.get("Subject", "")))


def _guest_reply(text):
    """A guest's answer in the calendar text, or None."""
    if text is None:
        return None
    try:
        return invitations.read_reply(text)
    except Exception:
        # not an answer, then; the forwarded-invitation path reports it
        return None


def _post_forwarded(user, text, subject):
    """A forwarded invitation, posted for the user, who is told how it
    went either way."""
    subject = subject.strip() or "(no subject)"
    invitation = None
    if text is not None:
        try:
            invitation = invitations.parse_invitation(text, user.time_zone)
        except Exception:
            logger.exception("Forwarded invitation could not be read")
    if invitation is None:
        invitations.notify(
            user,
            "Calendar: invitation not posted",
            f'The message "{subject}" had no calendar invitation in it, so '
            "nothing was posted. An Outlook or Teams invitation loses its "
            "calendar when it is forwarded the usual way: forward it as an "
            "attachment instead. Any other invitation needs its .ics file "
            "attached.",
        )
        return HttpResponse("No invitation", status=406)

    outcome, event = invitations.post_invitation(user, invitation)
    notes = {
        "created": ("Calendar: invitation posted", "Posted: {}."),
        "updated": ("Calendar: invitation updated", "Updated: {}."),
        "cancelled": ("Calendar: invitation cancelled", "Removed: {}."),
        "stale": (
            "Calendar: invitation not posted",
            "An older version of an invitation already posted arrived, so it "
            "was left as it is: {}.",
        ),
    }
    if outcome in notes:
        note_subject, note = notes[outcome]
        invitations.notify(user, note_subject, note.format(invitations.describe(event)))
    return HttpResponse("OK")


def _record_guest_reply(user, reply):
    """A guest's answer: put it on the guest and tell the user. An answer
    that matches nothing is dropped for good."""
    outcome, guest = invitations.record_reply(user, reply)
    if outcome != "answered":
        logger.info("A guest's reply (%s) was dropped: %s", reply.email, outcome)
        return HttpResponse("No matching invitation", status=406)
    who = guest.name or guest.email
    words = invitations.answer_words(guest)
    invitations.notify(
        user,
        f"Calendar: {who} {words} your invitation",
        f"{who} {words} {invitations.describe(guest.event)}.",
    )
    return HttpResponse("OK")
