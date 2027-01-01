from datetime import datetime
from types import SimpleNamespace

from django.conf import settings
from django.db import models
from django.utils import timezone

from accounts.models import CustomUser
from apps.common.models import ReminderMixin, TimestampMixin, is_zone, zone_or_default
from apps.common.recurrence import Rule, describe

__all__ = [
    "Event",
    "EventSeries",
    "EventGuest",
    "EventReminder",
    "CalendarSyncState",
    "PendingGoogleDeletion",
    "is_zone",
    "zone_or_default",
]


class EventSeries(TimestampMixin, models.Model):
    """A repeating event: the rule it repeats by and what each occurrence
    is. The occurrences are ordinary events (Event.series), made a while
    ahead and kept topped up (see recurrence.py), so everything that works
    on an event works on one occurrence.

    Attributes:
        user (int): whose calendar the series is on
        frequency (str): daily, weekly, monthly or yearly
        interval (int): every how many of them (2 = every other)
        weekdays (str): for a weekly series, the days it falls on, as
            weekday numbers (Monday 0) joined by commas
        monthly_by (str): for a monthly series, "day" (the same day of the
            month) or "weekday" (the same weekday of the same week: the
            second Tuesday, the last Friday)
        start (date): the first occurrence's day; the rule counts from it
        until (date): the last day an occurrence may fall on; blank for no end
        count (int): how many occurrences in all; blank for no limit
        generated_through (date): occurrences exist up to this day
        description, start_time, end_time, location, meeting_url, details:
            what each occurrence is
        span_days (int): how many days after its first an occurrence ends;
            0 for one on a single day
        time_zone (str): the zone the days and times are in
        reminders (list): each occurrence's notifications, as
            {"amount", "unit", "time"}
    """

    FREQUENCY_CHOICES = [
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
        ("yearly", "Yearly"),
    ]
    MONTHLY_BY_CHOICES = [("day", "Day of the month"), ("weekday", "Weekday")]

    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    frequency = models.CharField(max_length=10, choices=FREQUENCY_CHOICES)
    interval = models.PositiveIntegerField(default=1)
    weekdays = models.CharField(max_length=20, blank=True)
    monthly_by = models.CharField(
        max_length=10, choices=MONTHLY_BY_CHOICES, default="day"
    )
    start = models.DateField()
    until = models.DateField(blank=True, null=True)
    count = models.PositiveIntegerField(blank=True, null=True)
    generated_through = models.DateField()

    description = models.CharField(max_length=255, blank=True)
    start_time = models.TimeField(blank=True, null=True)
    end_time = models.TimeField(blank=True, null=True)
    span_days = models.PositiveIntegerField(default=0)
    time_zone = models.CharField(max_length=64, default=settings.TIME_ZONE)
    location = models.CharField(max_length=255, blank=True, null=True)
    meeting_url = models.URLField(max_length=2000, blank=True, default="")
    details = models.TextField(blank=True, default="")
    reminders = models.JSONField(default=list, blank=True)

    def __str__(self):
        return f"{self.description} ({self.frequency}) : {self.id}"

    @property
    def rule(self):
        """How the series repeats, as the shared Rule."""
        return Rule(
            frequency=self.frequency,
            start=self.start,
            interval=self.interval,
            weekdays=self.weekdays,
            monthly_by=self.monthly_by,
            until=self.until,
            count=self.count,
        )

    @property
    def summary(self):
        """The rule in words ("Weekly on Tuesday and Thursday")."""
        return describe(self.rule)

    class Meta:
        db_table = "app_event_series"


class Event(TimestampMixin, models.Model):
    """An event on a user's calendar.

    Attributes:
        user (int): the user whose calendar the event is on
        date (date): the day of the event, or its first day
        end_date (date): the last day of an event that runs over several
            days; blank for an event on one day
        start_time (time): when a timed event starts; blank for an all-day event
        end_time (time): when a timed event ends
        time_zone (str): the zone the date and times are in. Together they
            name an exact moment, so an event made while travelling keeps
            its moment wherever it is looked at from
        description (str): what the event is
        location (str): the place: an address, a room
        meeting_url (str): the link that joins a virtual meeting
        details (str): free text: a passcode, dial-in numbers, an agenda
        organizer_name, organizer_email (str): who sent the invitation the
            event came from; blank for an event made here
        google_id (str): the event's id on Google Calendar, when it is there
        ical_uid (str): the identifier of the invitation the event came from,
            so an updated or cancelled invitation finds it again
        ical_sequence (int): the invitation's revision; an older one is stale
        invite_uid (str): the identifier of the invitations this event sends
            to its guests (apps.calendar.invitations), set when the first
            goes out
        invite_sequence (int): the revision of those invitations, raised
            each time a change goes out
        google_synced_at (datetime): when the event was last pushed to Google
        series (int): the repeating event this is one occurrence of, if any
    """

    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    date = models.DateField()
    # Set only for an event over several days: its last day, inclusive. An
    # event on one day keeps this blank, so "is it multi-day" is one check.
    end_date = models.DateField(blank=True, null=True)
    start_time = models.TimeField(blank=True, null=True)
    end_time = models.TimeField(blank=True, null=True)
    time_zone = models.CharField(max_length=64, default=settings.TIME_ZONE)
    description = models.CharField(max_length=255, blank=True)
    # The place, as iCalendar's LOCATION: an address, a room. A meeting's
    # link is meeting_url, and its passcode and dial-in numbers are in
    # details.
    location = models.CharField(max_length=255, blank=True, null=True)
    # The link that joins a virtual meeting (Zoom, Teams, Meet, Webex): an
    # invitation's CONFERENCE, sent out as CONFERENCE and URL
    meeting_url = models.URLField(max_length=2000, blank=True, default="")
    # Free text, as iCalendar's DESCRIPTION and Google's description: what a
    # forwarded invitation says (passcode, meeting ID, dial-in numbers,
    # agenda), or anything the user writes
    details = models.TextField(blank=True, default="")
    # Who sent a forwarded invitation (its ORGANIZER), shown on the event;
    # blank for an event made here
    organizer_name = models.CharField(max_length=255, blank=True, default="")
    organizer_email = models.EmailField(blank=True, default="")
    # With Fastmail as the calendar synced with, the same two fields hold
    # the event's place there: its file's name, and for one occurrence of a
    # repeating event there the occurrence after a # (apps.calendar.fastmail)
    google_id = models.CharField(max_length=255, blank=True, null=True)
    # When this event was last successfully pushed to Google Calendar. NULL means
    # never pushed. The push is needed whenever this is NULL or older than
    # updated_at (a local edit since the last sync) — that single comparison
    # drives create, update, first-connect backfill, and retry-after-failure.
    # One more state: synced once and now without a google_id. That is an
    # event removed on Google and kept here (see detached_from_google); it is
    # never pushed again.
    google_synced_at = models.DateTimeField(null=True, blank=True)
    ical_uid = models.CharField(max_length=255, blank=True, null=True)
    ical_sequence = models.IntegerField(default=0)
    invite_uid = models.CharField(max_length=255, blank=True, default="")
    invite_sequence = models.IntegerField(default=0)
    series = models.ForeignKey(
        EventSeries,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="occurrences",
    )

    def __str__(self):
        return f"{self.description} : {self.id}"

    @property
    def last_date(self):
        """The day the event ends: its end date, or its only day."""
        return self.end_date or self.date

    @property
    def zone(self):
        return zone_or_default(self.time_zone)

    @property
    def start_at(self):
        """The moment a timed event starts; None for an all-day event."""
        if not self.start_time:
            return None
        return datetime.combine(self.date, self.start_time, tzinfo=self.zone)

    @property
    def end_at(self):
        """The moment a timed event ends; None without an end time."""
        if not self.end_time:
            return None
        return datetime.combine(self.last_date, self.end_time, tzinfo=self.zone)

    def in_zone(self, time_zone):
        """The event's date, end date and times as seen from a zone: what
        the list shows and the form opens with. An all-day event reads the
        same everywhere."""
        if not self.start_time:
            return SimpleNamespace(
                date=self.date,
                end_date=self.end_date,
                start_time=None,
                end_time=None,
            )
        zone = zone_or_default(time_zone)
        start = self.start_at.astimezone(zone)
        end = self.end_at.astimezone(zone) if self.end_at else None
        end_date = end.date() if end and end.date() > start.date() else None
        return SimpleNamespace(
            date=start.date(),
            end_date=end_date,
            start_time=start.time(),
            end_time=end.time() if end else None,
        )

    @property
    def detached_from_google(self):
        """True for an event that was deleted on Google and kept here.

        The user took it off their Google calendar on purpose, so it must not
        go back as a new Google event. It is told apart from an event that was
        never pushed (no google_id, no google_synced_at) by still carrying
        the time of its last sync.
        """
        return not self.google_id and self.google_synced_at is not None

    class Meta:
        db_table = "app_event"
        indexes = [
            models.Index(fields=["user", "date"]),
            models.Index(fields=["user", "ical_uid"]),
        ]


class EventGuest(models.Model):
    """Someone invited to an event (apps.calendar.invitations): their
    address, and how they answered the invitation, if they have."""

    STATUS_CHOICES = [
        ("needs-action", "Invited"),
        ("accepted", "Accepted"),
        ("declined", "Declined"),
        ("tentative", "Maybe"),
    ]

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="guests")
    email = models.EmailField()
    name = models.CharField(max_length=100, blank=True, default="")
    status = models.CharField(
        max_length=12, choices=STATUS_CHOICES, default="needs-action"
    )
    invited_at = models.DateTimeField(default=timezone.now)
    responded_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        db_table = "app_event_guest"
        ordering = ["invited_at"]
        constraints = [
            models.UniqueConstraint(fields=["event", "email"], name="guest_once")
        ]

    def __str__(self):
        return f"{self.email} ({self.status}) : {self.event_id}"

    @property
    def answered(self):
        return self.status != "needs-action"


class EventReminder(ReminderMixin):
    """A notification for an event (see ReminderMixin)."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="reminders")

    class Meta(ReminderMixin.Meta):
        db_table = "app_event_reminder"

    @property
    def target(self):
        return self.event

    @property
    def target_id(self):
        return self.event_id

    @property
    def target_user(self):
        return self.event.user

    @property
    def target_start_at(self):
        return self.event.start_at

    @property
    def target_date(self):
        return self.event.date


class CalendarSyncState(models.Model):
    """Where a user's sync with their other calendar stands: for Google the
    token its incremental sync continues from, for Fastmail what the
    calendar held when it was last read (``resources``: each event file's
    etag, which of them repeat, and the day those were last laid out)."""

    user = models.OneToOneField(
        CustomUser, on_delete=models.CASCADE, related_name="calendar_sync_state"
    )
    sync_token = models.TextField(null=True, blank=True)
    resources = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    last_sync_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Sync state for {self.user}"

    class Meta:
        db_table = "app_calendar_sync_state"


class PendingGoogleDeletion(models.Model):
    """A Google Calendar event that must be deleted remotely after a local
    delete whose push failed. The Event row is gone, so the marker can't live on
    it; reconcile() drains this and removes the record once Google confirms."""

    user = models.ForeignKey(CustomUser, on_delete=models.CASCADE)
    google_id = models.CharField(max_length=255)
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Pending deletion of {self.google_id}"

    class Meta:
        db_table = "app_calendar_pending_deletion"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "google_id"], name="unique_pending_deletion"
            ),
        ]
