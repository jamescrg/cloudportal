"""Calendar sync orchestration.

Keeps the inline push-on-save working, while making the whole thing
eventually-consistent: `reconcile()` re-pushes anything that still needs it.
"Needs pushing" is derived purely from the data — google_synced_at IS NULL
(never pushed) or updated_at > google_synced_at (edited since the last push)
— so a failed push needs no special flag: it just leaves google_synced_at
behind and the next reconcile retries it. This one comparison also covers
the first-ever connect (every event has a NULL google_synced_at, so
connecting adopts them all).

The other calendar is Google's or Fastmail's, whichever the user chose in
Settings (CustomUser.calendar_sync_with): one or the other, never both.
Each is a module with the same few functions (apps.calendar.google,
apps.calendar.fastmail), and the fields named for Google on an event
(google_id, google_synced_at) hold its place and sync time on whichever
it is. Changing from one to the other starts afresh (forget_remote).
"""

from logging import getLogger

from django.db.models import F, Q

import apps.calendar.fastmail as fastmail
import apps.calendar.google as google
from apps.calendar.models import CalendarSyncState, Event, PendingGoogleDeletion

logger = getLogger(__name__)


def remote_for(user):
    """The calendar the user's events sync with: the Google or the
    Fastmail module."""
    return fastmail if user.calendar_sync_with == fastmail.FASTMAIL else google


def remote_name(user):
    return user.get_calendar_sync_with_display()


def is_connected(user):
    """Whether the calendar chosen has an account connected, sync on or
    off."""
    if user.calendar_sync_with == fastmail.FASTMAIL:
        return fastmail.is_connected(user)
    return bool(user.google_credentials)


def forget_remote(user):
    """Start afresh, as the user changes which calendar they sync with or
    disconnects it: no event here has a place on the other calendar any
    more, nothing waits to be deleted there, and the next sync is a first
    one, which sends up everything kept here."""
    Event.objects.filter(user=user).update(google_id=None, google_synced_at=None)
    PendingGoogleDeletion.objects.filter(user=user).delete()
    CalendarSyncState.objects.filter(user=user).delete()


def push_event(event):
    """Push one event to the other calendar. Returns 'ok' | 'failed' |
    'skipped'.

    'skipped' = not connected, or detached from Google (deleted there and
                kept here).
    'failed'  = sync attempted but the API call failed; google_synced_at is left
                behind so reconcile() retries it.
    """
    remote = remote_for(event.user)
    if not remote.check_credentials(event.user):
        return "skipped"
    # Deleted on Google and kept here: pushing it would put back what the
    # user removed, however it is edited afterwards.
    if event.detached_from_google:
        return "skipped"

    if event.google_id:
        ok = bool(remote.edit_event(event))
    else:
        google_id = remote.add_event(event)
        ok = bool(google_id)
        if ok:
            event.google_id = google_id

    if not ok:
        return "failed"

    # Mark synced. .update() (not .save()) so we don't re-bump updated_at;
    # F("updated_at") pins synced_at to the row's current edit time, so it's
    # only "dirty" again after a genuine later edit.
    Event.objects.filter(pk=event.pk).update(
        google_id=event.google_id,
        google_synced_at=F("updated_at"),
    )
    return "ok"


def delete_event_remote(event):
    """Remove an event from Google after a local delete. Returns
    'ok' | 'failed' | 'queued' | 'skipped'. Queues a retry on failure or when
    offline so reconcile() can finish it once connected. Anything with a
    google_id must be removed to avoid orphans."""
    if not event.google_id:
        return "skipped"

    remote = remote_for(event.user)
    if not remote.check_credentials(event.user):
        _queue_deletion(event.user, event.google_id)
        return "queued"

    if remote.delete_event(event):
        return "ok"

    _queue_deletion(event.user, event.google_id)
    return "failed"


def _queue_deletion(user, google_id):
    PendingGoogleDeletion.objects.get_or_create(user=user, google_id=google_id)


def reconcile(user):
    """Flush a user's pending local changes to Google and drain their queued
    deletions.

    Idempotent and safe to run repeatedly — called on (re)connect and from the
    calendar-sync schedule (before the pull). No-op when not connected.
    """
    summary = {"pushed": 0, "deleted": 0, "failed": 0}
    remote = remote_for(user)
    if not remote.check_credentials(user):
        return summary

    # Deletions first, so local removals reach Google before the pull (which
    # would otherwise re-create them) and a re-created-then-deleted id can't
    # linger.
    for pending in PendingGoogleDeletion.objects.filter(user=user):
        if remote.delete_event_by_id(user, pending.google_id):
            pending.delete()
            summary["deleted"] += 1
        else:
            summary["failed"] += 1

    # Events never pushed, or edited since their last successful push. A
    # synced event with no google_id was deleted on Google and kept here
    # (Event.detached_from_google); push_event would skip it, so it is left
    # out of the count as well.
    needs_push = (
        Event.objects.filter(user=user)
        .filter(
            Q(google_synced_at__isnull=True) | Q(updated_at__gt=F("google_synced_at"))
        )
        .exclude(
            Q(google_id__isnull=True) | Q(google_id=""),
            google_synced_at__isnull=False,
        )
    )
    for event in needs_push.iterator():
        result = push_event(event)
        if result == "ok":
            summary["pushed"] += 1
        elif result == "failed":
            summary["failed"] += 1

    logger.info(
        "Calendar reconcile for %s: pushed=%s deleted=%s failed=%s",
        user,
        summary["pushed"],
        summary["deleted"],
        summary["failed"],
    )
    return summary


def delete_remote_by_id(user, remote_id):
    """Take a deleted event off the other calendar now, where it can be.
    True when it is gone."""
    remote = remote_for(user)
    return bool(
        remote.check_credentials(user) and remote.delete_event_by_id(user, remote_id)
    )


def sync_user(user_id):
    """One user's sync, as a background job: the first with a calendar
    just connected, which may take a while."""
    from accounts.models import CustomUser

    user = CustomUser.objects.filter(pk=user_id, is_active=True).first()
    if user is not None and remote_for(user).check_credentials(user):
        scheduled_sync(user)


def sync_soon(user):
    """Queue the user's sync to run now, apart from the request."""
    from django_q.tasks import async_task

    async_task(
        "apps.calendar.sync.sync_user", user.pk, task_name=f"calendar sync {user.pk}"
    )


def scheduled_sync(user):
    if remote_for(user) is fastmail:
        # The first look at Fastmail comes before anything goes up, so an
        # invitation already here from a forward is joined to Fastmail's
        # copy of it and not sent up as a second
        first = not CalendarSyncState.objects.filter(user=user).exists()
        pulled = fastmail.sync_from_fastmail(user) if first else None
        reconciled = reconcile(user)
        if not first:
            pulled = fastmail.sync_from_fastmail(user)
        return {"reconciled": reconciled, "pulled": pulled}

    reconciled = reconcile(user)
    pulled = google.sync_from_google(user)

    return {"reconciled": reconciled, "pulled": pulled}


def sync_all():
    """The scheduled job: sync every user who has sync on and the calendar
    they chose connected. One user's failure is logged and the rest still
    sync. Returns {"synced", "failed"}."""
    from accounts.models import CustomUser

    users = CustomUser.objects.filter(is_active=True, calendar_sync=True)
    summary = {"synced": 0, "failed": 0}
    for user in users:
        # (check_credentials also says no on a machine that does not sync:
        # settings.CALENDAR_SYNC)
        if not remote_for(user).check_credentials(user):
            continue
        # Push local changes + drain queued deletions first, so local
        # removals reach Google before the pull (which would otherwise
        # re-create them) and any previously failed pushes get retried.
        try:
            scheduled_sync(user)
        except Exception:
            logger.exception("Calendar sync failed for %s", user)
            summary["failed"] += 1
        else:
            summary["synced"] += 1
    return summary
