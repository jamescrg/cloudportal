"""Move the meeting links typed into locations into meeting_url: a
location holding a link loses it, and what else it said goes to details."""

import re

from django.db import migrations

URL = re.compile(r"https?://[^\s<>\"'\[\]()]+", re.IGNORECASE)
GLUED = re.compile(r"(Meeting ID|Passcode|Password)", re.IGNORECASE)
URL_LIMIT = 2000


def _split(location):
    # Put the labels a pasted invitation runs on into the link with no
    # space ("...?pwd=abc123Meeting ID: 993") each on a line of their own
    text = GLUED.sub(lambda m: "\n" + m.group(0), location)
    url = URL.search(text).group(0).rstrip(".,;:!?")
    rest = text.replace(url, "\n", 1)
    rest = "\n".join(line.strip() for line in rest.splitlines() if line.strip())
    return url, rest


def move_links(apps, schema_editor):
    for name in ("Event", "EventSeries"):
        model = apps.get_model("calendar", name)
        for row in model.objects.filter(location__iregex=r"https?://"):
            url, rest = _split(row.location)
            if len(url) > URL_LIMIT:
                continue
            details = f"{rest}\n\n{row.details}".strip() if rest else row.details
            # .update(): the event's updated_at stays, so it is not pushed
            # to Google for a move that changes nothing there; Google's
            # copy is read the same way when it next comes down
            model.objects.filter(pk=row.pk).update(
                meeting_url=url, details=details, location=None
            )


class Migration(migrations.Migration):
    dependencies = [("calendar", "0010_meeting_details")]

    operations = [migrations.RunPython(move_links, migrations.RunPython.noop)]
