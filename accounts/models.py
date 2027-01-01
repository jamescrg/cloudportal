from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.crypto import salted_hmac

from accounts.managers import CustomUserManager

# The icons a user may choose to stand for them in the top bar (Lucide
# names), the plain person first, as the default
NAV_ICONS = [
    ("user", "Person"),
    ("chess-king", "King"),
    ("chess-queen", "Queen"),
    ("chess-rook", "Rook"),
    ("chess-bishop", "Bishop"),
    ("chess-knight", "Knight"),
    ("chess-pawn", "Pawn"),
    ("hamburger", "Hamburger"),
    ("toolbox", "Toolbox"),
    ("smile", "Smile"),
    ("laugh", "Laugh"),
    ("cat", "Cat"),
    ("dog", "Dog"),
    ("rabbit", "Rabbit"),
    ("squirrel", "Squirrel"),
    ("panda", "Panda"),
    ("turtle", "Turtle"),
    ("feather", "Feather"),
    ("bird", "Bird"),
    ("birdhouse", "Birdhouse"),
    ("rat", "Rat"),
    ("origami", "Origami"),
    ("rose", "Rose"),
    ("snail", "Snail"),
]


class CustomUser(AbstractUser):
    objects = CustomUserManager()

    def _get_session_auth_hash(self, secret=None):
        # Django's own hash, with the sign-out-everywhere count mixed in once
        # there is one; at nought it is exactly Django's, so adding it
        # signed no one out
        value = self.password
        if self.sessions_ended:
            value = f"{value}:{self.sessions_ended}"
        return salted_hmac(
            "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash",
            value,
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    class Meta(AbstractUser.Meta):
        constraints = [
            # Sign-in is by email (accounts.backends), so no two accounts
            # may share one, in any case
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_customuser_email_unique",
                condition=~Q(email=""),
            ),
        ]

    ROLE_OPTIONS = (
        ("ADMIN", "Admin"),
        ("USER", "User"),
        # For someone outside to try the Firefox extension with: kept to
        # the Favorites page (accounts.middleware)
        ("TEST", "Test"),
    )

    role = models.CharField(max_length=5, choices=ROLE_OPTIONS, default="USER")
    zip = models.IntegerField(null=True, blank=True)
    phone_number = models.CharField(max_length=20, blank=True, default="")
    sms_notifications = models.BooleanField(default=False)
    notification_email = models.EmailField(blank=True, default="")
    # How notifications reach the user unless one says otherwise: by email,
    # pushed to the ntfy app, or as a card on the home page (the choices
    # are apps.common.models.CHANNEL_CHOICES; see apps.common.notify). It is
    # the default for each new notification on an event or task. ntfy
    # delivers to anyone subscribed to a topic on a server, so the topic,
    # which reads as the user's (cpl-james-k3v9qx2m), ends in a random tail
    # (apps.settings.views._new_ntfy_topic); a server that is not open to
    # all wants an access token. The phone app (Android, for tasks only:
    # apps.common.models.TASK_CHANNEL_CHOICES) may be the default too; an
    # event's notification, or a task's while the app is not connected,
    # then goes by email (apps.common.forms.ReminderFormBase).
    NOTIFY_CHOICES = (
        ("email", "Email"),
        ("ntfy", "Push"),
        ("home", "Homepage"),
        ("app", "Phone app"),
    )
    notify_by = models.CharField(max_length=10, choices=NOTIFY_CHOICES, default="email")
    ntfy_server = models.URLField(default="https://ntfy.sh")
    ntfy_topic = models.CharField(max_length=64, blank=True, default="")
    ntfy_token = models.CharField(max_length=128, blank=True, default="")
    google_credentials = models.TextField(null=True, blank=True)
    # Whether the calendar syncs with Google Calendar. Separate from linking
    # a Google account, which contacts and the home page also use.
    calendar_sync = models.BooleanField(default=False)
    # Which calendar it syncs with when sync is on: one or the other, never
    # both, so an event is never sent to two calendars that may themselves
    # be joined
    SYNC_GOOGLE, SYNC_FASTMAIL = "google", "fastmail"
    SYNC_CHOICES = ((SYNC_GOOGLE, "Google Calendar"), (SYNC_FASTMAIL, "Fastmail"))
    calendar_sync_with = models.CharField(
        max_length=10, choices=SYNC_CHOICES, default=SYNC_GOOGLE
    )
    # The Fastmail account the calendar syncs with (apps.calendar.fastmail):
    # JSON of its username, an app password made for CalDAV, and the
    # calendar chosen, by its address and name. Blank until one is connected.
    fastmail_credentials = models.TextField(blank=True, default="")
    # Where the user is now, as their browser reports it on each page load.
    # Times they type are read in this zone, and the list and notifications
    # are shown and sent in it.
    time_zone = models.CharField(max_length=64, default="America/New_York")
    # Forwarded invitations: the unguessable part of the address the user
    # forwards them to, and the addresses (besides their own) they forward
    # from. One address per line.
    calendar_inbound_token = models.CharField(
        max_length=32, blank=True, null=True, unique=True
    )
    calendar_forward_from = models.TextField(blank=True, default="")
    # A Kosmos to overlay on the calendar (apps.calendar.kosmos): the site's
    # address and the user's Kosmos token, from its Claude Desktop page
    kosmos_url = models.URLField(blank=True, default="")
    kosmos_token = models.CharField(max_length=64, blank=True, default="")
    extension_token = models.CharField(
        max_length=64, blank=True, null=True, unique=True
    )
    search_engine = models.TextField(default="google", blank=True)
    home_events = models.IntegerField(default=0)
    home_events_hidden = models.DateField(null=True, blank=True)
    home_tasks = models.IntegerField(default=0)
    home_tasks_hidden = models.DateField(null=True, blank=True)
    home_due_tasks = models.IntegerField(default=0)
    home_due_tasks_hidden = models.DateField(null=True, blank=True)
    # The Quotes panel: shown on the home page (and hidden for a day by its
    # close button, like the other sections); picked at random (a shuffle
    # that comes round once before repeating) or in order; and the user's
    # place in their quotes, with the day it was last moved on
    home_quotes = models.IntegerField(default=1)
    home_quotes_hidden = models.DateField(null=True, blank=True)
    quotes_mode = models.CharField(max_length=10, default="random")
    quotes_cursor = models.IntegerField(default=0)
    quotes_cursor_date = models.DateField(null=True, blank=True)
    home_search = models.IntegerField(default=0)
    home_weather = models.IntegerField(default=1)
    # the home page's favorites carry their sites' icons, washed in the
    # theme's colour (thematic) unless the user would rather see them in
    # their own
    home_icons = models.IntegerField(default=1)
    home_icons_muted = models.IntegerField(default=1)
    weather_lat = models.FloatField(null=True, blank=True)
    weather_lon = models.FloatField(null=True, blank=True)
    # the place at those coordinates, looked up once and shown as the
    # weather page's title
    weather_place = models.CharField(max_length=120, blank=True, default="")
    # the keys of the weather alerts the user has cleared from the page;
    # an alert's key is its event with its start and end, and a key is
    # dropped once its alert has ended
    weather_dismissed_alerts = models.JSONField(default=list, blank=True)
    # the weather page's units: imperial (°F, mph, inches, miles) or
    # metric (°C, km/h, mm, km)
    weather_units = models.CharField(max_length=8, default="imperial")
    favorites_folder = models.IntegerField(default=0)
    contacts_folder = models.IntegerField(default=0)
    contacts_contact = models.IntegerField(default=0)
    notes_folder = models.IntegerField(default=0)
    notes_note = models.IntegerField(default=0)
    tasks_folder = models.IntegerField(default=0)
    tasks_folders = models.JSONField(default=list)
    tasks_active_folder = models.IntegerField(default=0)
    # each task list's view, as last chosen: "inbox", "all" or a folder's
    # id -> {"sort": "title", "date": "unscheduled"}, the sort and the
    # date dropdown's preset
    task_views = models.JSONField(default=dict, blank=True)
    encryption_salt = models.CharField(max_length=44, blank=True, default="")
    # The PBKDF2 round count the notes key was derived with (static/js/
    # crypto.js). Keys made before the count was recorded used 100,000; a
    # new or changed passphrase takes the current count from the client
    encryption_iterations = models.PositiveIntegerField(default=100000)
    # Notes are encrypted under one random key that never leaves the
    # browser in the clear. The passphrase seals it (wrapped_key: the key
    # encrypted under a key derived from passphrase + salt), and a
    # recovery code, when one has been made, seals it a second way under
    # its own salt. Empty wrapped_key with a salt is the earlier scheme,
    # where the passphrase-derived key encrypted the notes directly; a
    # passphrase change moves a user over.
    encryption_wrapped_key = models.TextField(blank=True, default="")
    encryption_recovery_salt = models.CharField(max_length=44, blank=True, default="")
    encryption_recovery_wrapped_key = models.TextField(blank=True, default="")
    # A new note starts encrypted while encryption is on, unless turned off
    # in Settings › Encryption; nothing without a salt
    encryption_by_default = models.BooleanField(default=True)
    # Two-step sign-in with an authenticator app (accounts.totp): the shared
    # secret, set once the user has confirmed a code from the app (empty
    # means it is off), and the last 30-second step whose code was taken,
    # so a code can't be used twice
    totp_secret = models.CharField(max_length=32, blank=True, default="")
    totp_last_step = models.BigIntegerField(null=True, blank=True)
    # Bumped by "Sign out everywhere" (Settings > Security). It goes into
    # the hash every session is checked against, so each session made
    # before the bump stops matching and is signed out
    sessions_ended = models.PositiveIntegerField(default=0)
    # The icon that stands for the user in the top bar, opening the account
    # menu (one of NAV_ICONS)
    nav_icon = models.CharField(max_length=40, choices=NAV_ICONS, default="user")


class LoginThrottle(models.Model):
    """Failed sign-ins for one email address, so repeated guessing has to
    wait (accounts.throttle). Keyed on the address as typed, folded to
    lower case, whether or not an account has it, so the waits don't
    reveal which addresses are real."""

    login = models.CharField(max_length=254, unique=True)
    failures = models.PositiveIntegerField(default=0)
    last_failure = models.DateTimeField()
    locked_until = models.DateTimeField(null=True, blank=True)


class RecoveryCode(models.Model):
    """A one-time code that stands in for the authenticator app, for when
    the phone is lost. Only a hash is kept; the codes themselves are shown
    once, when they are made."""

    user = models.ForeignKey(
        CustomUser, on_delete=models.CASCADE, related_name="recovery_codes"
    )
    code_hash = models.CharField(max_length=64)
    used_at = models.DateTimeField(null=True, blank=True)
