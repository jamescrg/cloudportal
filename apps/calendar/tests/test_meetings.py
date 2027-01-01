"""Virtual meetings: an invitation's join link, details and organizer are
kept on the event, shown in its dialog, sent out again in the user's own
invitations and carried to Google and back; the links typed into
locations before there was a field for them are moved into it."""

from datetime import date, time
from importlib import import_module

import pytest
from django.urls import reverse

import apps.calendar.google as google
from apps.calendar import invitations, meetings, recurrence
from apps.calendar.models import Event, EventGuest
from apps.common import notify

from .test_invitations import ics

pytestmark = pytest.mark.django_db

TIMES = "DTSTART:20300304T140000Z\r\nDTEND:20300304T150000Z\r\nSUMMARY:German class"

ZOOM_LINK = "https://us02web.zoom.us/j/81234567890?pwd=AbC123xyz"
TEAMS_LINK = (
    "https://teams.microsoft.com/l/meetup-join/19%3ameeting_NjQ5%40thread.v2/0"
    "?context=%7b%22Tid%22%3a%22abc%22%7d"
)
MEET_LINK = "https://meet.google.com/abc-defg-hij"


# --- finding the link --------------------------------------------------------


def test_a_link_run_on_into_its_labels_ends_at_them():
    text = f"Join Zoom Meeting{ZOOM_LINK}Meeting ID: 812 3456 7890Passcode: 1234"
    assert meetings.find_meeting_url(text) == ZOOM_LINK


def test_a_teams_link_in_angle_brackets():
    text = f"Microsoft Teams meeting\nClick here to join <{TEAMS_LINK}>\nMeeting ID: 1"
    assert meetings.find_meeting_url(text) == TEAMS_LINK


def test_only_a_meeting_services_link_is_a_meeting_link():
    assert meetings.find_meeting_url("Map: https://maps.example.com/court") == ""
    assert meetings.is_meeting_url(ZOOM_LINK)
    assert meetings.is_meeting_url(MEET_LINK)
    assert not meetings.is_meeting_url("https://notzoom.us.example.com/j/1")


def test_googles_html_text_is_read_as_plain_text():
    assert meetings.plain_text("Line one<br>Line &amp; two<p>x</p>") == (
        "Line one\nLine & two\nx"
    )


# --- forwarded in ------------------------------------------------------------


def test_a_zoom_invitation_keeps_its_link_and_its_text():
    invitation = invitations.parse_invitation(
        ics(
            f"{TIMES}\r\nLOCATION:{ZOOM_LINK}\r\n"
            "DESCRIPTION:Meeting ID: 812 3456 7890\\nPasscode: 1234"
        )
    )

    assert invitation.meeting_url == ZOOM_LINK
    assert invitation.location == ""
    assert invitation.details == "Meeting ID: 812 3456 7890\nPasscode: 1234"
    assert (invitation.organizer_name, invitation.organizer_email) == (
        "Wife",
        "wife@example.com",
    )


def test_a_teams_invitation_takes_its_link_from_its_own_property():
    invitation = invitations.parse_invitation(
        ics(
            f"{TIMES}\r\nLOCATION:Microsoft Teams Meeting\r\n"
            f"X-MICROSOFT-SKYPETEAMSMEETINGURL:{TEAMS_LINK}\r\n"
            "DESCRIPTION:Join on your computer"
        )
    )

    assert invitation.meeting_url == TEAMS_LINK
    assert invitation.location == ""


def test_a_teams_invitation_with_its_link_only_in_its_text():
    invitation = invitations.parse_invitation(
        ics(
            f"{TIMES}\r\nLOCATION:Microsoft Teams Meeting\r\n"
            f"DESCRIPTION:Join the meeting now<{TEAMS_LINK}>\\nMeeting ID: 1"
        )
    )

    assert invitation.meeting_url == TEAMS_LINK
    assert "Meeting ID: 1" in invitation.details


def test_a_meet_invitation_takes_its_conference_link():
    invitation = invitations.parse_invitation(
        ics(
            f"{TIMES}\r\nLOCATION:Room 4\r\n"
            "CONFERENCE;VALUE=URI;FEATURE=PHONE:tel:+1-555-0100\r\n"
            f"CONFERENCE;VALUE=URI;FEATURE=VIDEO:{MEET_LINK}"
        )
    )

    assert invitation.meeting_url == MEET_LINK
    assert invitation.location == "Room 4"


def test_googles_own_property_is_read_too():
    invitation = invitations.parse_invitation(
        ics(f"{TIMES}\r\nX-GOOGLE-CONFERENCE:{MEET_LINK}")
    )
    assert invitation.meeting_url == MEET_LINK


def test_a_posted_invitation_keeps_its_meeting_and_its_organizer(user):
    invitation = invitations.parse_invitation(
        ics(f"{TIMES}\r\nLOCATION:{ZOOM_LINK}\r\nDESCRIPTION:Passcode: 1234")
    )

    outcome, event = invitations.post_invitation(user, invitation)

    event.refresh_from_db()
    assert outcome == "created"
    assert event.meeting_url == ZOOM_LINK
    assert event.details == "Passcode: 1234"
    assert event.location is None
    assert (event.organizer_name, event.organizer_email) == (
        "Wife",
        "wife@example.com",
    )


# --- sent out ----------------------------------------------------------------


@pytest.fixture
def meeting(user):
    return Event.objects.create(
        user=user,
        description="German class",
        date=date(2030, 3, 4),
        start_time=time(9),
        end_time=time(10),
        meeting_url=ZOOM_LINK,
        details="Passcode: 1234",
    )


def test_an_invitation_sent_carries_the_link_and_the_text(meeting, settings):
    settings.CALENDAR_INBOUND_ADDRESS = "calendar@mail.example.com"
    meeting.invite_uid = "x@cloudportal"
    guest = EventGuest(event=meeting, email="ann@example.org")

    text = invitations.calendar_text_for(meeting, [guest], "REQUEST")
    unfolded = text.replace("\r\n ", "")

    assert f"LOCATION:{ZOOM_LINK}" in unfolded
    assert f"URL:{ZOOM_LINK}" in unfolded
    assert f"CONFERENCE;FEATURE=VIDEO;LABEL=Join;VALUE=URI:{ZOOM_LINK}" in unfolded
    assert f"DESCRIPTION:Join: {ZOOM_LINK}\\n\\nPasscode: 1234" in unfolded
    # and reads back as the same meeting
    read = invitations.parse_invitation(text)
    assert read.meeting_url == ZOOM_LINK
    assert read.location == ""


def test_the_email_gives_the_link_and_the_text(meeting, settings, mailoutbox):
    settings.CALENDAR_INBOUND_ADDRESS = "calendar@mail.example.com"
    guest = EventGuest.objects.create(event=meeting, email="ann@example.org")

    assert invitations.send_invitation(meeting, [guest]) == 1

    assert f"Join: {ZOOM_LINK}\n\nPasscode: 1234" in mailoutbox[-1].body


def test_a_new_link_or_text_is_a_change_the_guests_hear_of(meeting):
    before = invitations.details(meeting)
    meeting.details = "Passcode: 9999"
    assert invitations.details(meeting) != before


def test_a_reminder_gives_the_link(meeting, user):
    assert f"Join: {ZOOM_LINK}" in notify._event_lines(user, meeting)


# --- the dialog and the list -------------------------------------------------


def test_the_form_saves_the_link_and_the_details(client, meeting):
    client.post(
        reverse("calendar:edit", args=[meeting.id]),
        {
            "description": "German class",
            "date": "2030-03-04",
            "start_time": "09:00",
            "end_time": "10:00",
            "meeting_url": MEET_LINK,
            "details": "Dial in: +1 555 0100",
        },
    )

    meeting.refresh_from_db()
    assert meeting.meeting_url == MEET_LINK
    assert meeting.details == "Dial in: +1 555 0100"


def test_the_event_shows_its_organizer_and_a_join_button(client, meeting):
    meeting.organizer_name = "Goethe Zentrum"
    meeting.organizer_email = "office@example.org"
    meeting.save()

    page = client.get(reverse("calendar:edit", args=[meeting.id])).content.decode()

    assert "Organizer: Goethe Zentrum (office@example.org)" in " ".join(page.split())
    assert f'href="{ZOOM_LINK}"' in page
    assert ">Join</a>" in page
    assert '<span class="form-more-hint">Meeting link, Details</span>' in page


def test_an_event_with_no_meeting_has_no_join_button(client, event):
    page = client.get(reverse("calendar:edit", args=[event.id])).content.decode()

    assert ">Join</a>" not in page
    assert "Organizer:" not in page


# --- repeating ---------------------------------------------------------------


def test_the_occurrences_of_a_repeating_meeting_carry_its_link(meeting):
    recurrence.start_series(
        meeting, recurrence.rule_for("daily", 1, [], meeting.date), today=meeting.date
    )

    later = meeting.series.occurrences.exclude(pk=meeting.pk).first()
    assert (later.meeting_url, later.details) == (ZOOM_LINK, "Passcode: 1234")

    meeting.meeting_url = MEET_LINK
    meeting.details = ""
    meeting.save()
    recurrence.update_following(meeting.series, meeting)
    later.refresh_from_db()
    assert (later.meeting_url, later.details) == (MEET_LINK, "")


# --- Google ------------------------------------------------------------------


def test_the_link_and_the_details_go_up_to_google(meeting):
    body = google._event_body(meeting)

    assert body["location"] == ZOOM_LINK
    assert body["description"] == f"Join: {ZOOM_LINK}\n\nPasscode: 1234"

    meeting.location = "Room 4"
    assert google._event_body(meeting)["location"] == "Room 4"


def test_what_went_up_comes_back_down_the_same(meeting):
    read = google._parse_google_event(google._event_body(meeting))

    assert read["meeting_url"] == ZOOM_LINK
    assert read["details"] == "Passcode: 1234"
    assert read["location"] is None


def test_googles_own_meeting_is_the_link():
    read = google._parse_google_event(
        {
            "start": {"date": "2030-03-04"},
            "end": {"date": "2030-03-05"},
            "location": "Room 4",
            "description": "Bring the <b>book</b>",
            "hangoutLink": MEET_LINK,
        }
    )

    assert read["meeting_url"] == MEET_LINK
    assert read["location"] == "Room 4"
    assert read["details"] == "Bring the book"


def test_an_event_with_no_meeting_on_google_has_none_here():
    read = google._parse_google_event(
        {"start": {"date": "2030-03-04"}, "end": {"date": "2030-03-05"}}
    )

    assert (read["meeting_url"], read["details"], read["location"]) == ("", "", None)


# --- the links that were typed into locations --------------------------------


def test_a_link_in_a_location_is_split_from_what_stood_beside_it():
    split = import_module("apps.calendar.migrations.0011_move_meeting_links")._split

    assert split(ZOOM_LINK) == (ZOOM_LINK, "")
    assert split(f"{ZOOM_LINK}Passcode: 1234") == (ZOOM_LINK, "Passcode: 1234")
    assert split(f"Zoom {ZOOM_LINK}, code 1234") == (ZOOM_LINK, "Zoom\n, code 1234")
