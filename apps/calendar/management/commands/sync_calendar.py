"""
Sync events with the calendar each user chose (Google or Fastmail), both ways.

The Django-Q cluster runs this every 5 minutes (the "calendar-sync"
schedule in apps/management/schedules.py); this command runs it by hand.
"""

from django.core.management.base import BaseCommand

from apps.calendar import sync


class Command(BaseCommand):
    help = "Sync events with Google Calendar or Fastmail (two-way) for every connected user"

    def handle(self, *args, **options):
        result = sync.sync_all()
        self.stdout.write(
            self.style.SUCCESS(
                f"Calendar sync: {result['synced']} user(s) synced, "
                f"{result['failed']} failed"
            )
        )
