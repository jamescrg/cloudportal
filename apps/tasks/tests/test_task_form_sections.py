"""The task dialog is a set of sections that share a name, so one is open
at a time: Task, what nearly every edit is for; More options, the folder,
the status, whether it is archived and how it repeats; and Notifications.
A folded section says what it holds."""

from datetime import date

import pytest
from django.urls import reverse

from apps.tasks.forms import TaskForm
from apps.tasks.models import TaskReminder

pytestmark = pytest.mark.django_db

OPEN = "open data-open"


def _names(fields):
    return [field.name for field in fields]


def _html(client, task):
    return client.get(reverse("tasks-form", args=[task.id])).content.decode()


@pytest.fixture
def dated(task):
    task.due_date = date(2030, 3, 4)
    task.save()
    return task


def test_the_dialog_has_three_sections_and_opens_on_task(client, task):
    form = TaskForm(instance=task)
    assert _names(form.main_fields) == ["title", "due_date", "due_time", "priority"]
    assert _names(form.more_fields) == ["status", "archived"]
    assert not form.more_open

    html = _html(client, task)
    assert html.count('name="task-sections"') == 3
    assert html.count(OPEN) == 1
    assert '<details id="reminders"' in html
    # Every field is in the form once, the seldom used under More options
    for name in ("title", "due_date", "folder", "status", "archived", "repeat"):
        assert html.count(f'name="{name}"') == 1
    assert html.index('name="priority"') < html.index("More options")
    assert html.index("More options") < html.index('name="folder"')


def test_folded_more_options_says_nothing_of_the_folder(client, task, folders):
    task.folder = folders[1]
    task.save()
    assert TaskForm(instance=task).more_summary == ""
    assert "form-more-hint" not in _html(client, task)


def test_folded_more_options_says_a_task_is_completed_or_archived(client, task):
    task.status = 1
    task.archived = True
    task.save()

    assert TaskForm(instance=task).more_summary == "Completed, Archived"
    html = _html(client, task)
    assert '<span class="form-more-hint">Completed, Archived</span>' in html


def test_folded_more_options_says_a_task_repeats(task):
    form = TaskForm(instance=task, initial={"repeat": "weekly"})
    assert form.more_summary == "Repeat"


def test_more_options_opens_on_an_error_inside_it(client, task):
    data = {"title": task.title, "priority": 5, "repeat": "daily", "interval": 0}
    form = TaskForm(data, instance=task)
    assert not form.is_valid()
    assert form.more_open

    html = client.post(reverse("tasks-form", args=[task.id]), data).content.decode()
    assert html.count(OPEN) == 1
    # the open one is the second, past where the Task section closes
    assert html.index("</details>") < html.index(OPEN) < html.index("More options")


def test_task_stays_open_when_an_error_is_in_it(task):
    form = TaskForm(
        {"title": "", "priority": 5, "repeat": "daily", "interval": 0}, instance=task
    )
    assert not form.is_valid()
    assert not form.more_open


def test_changed_notifications_come_back_open(client, dated):
    response = client.post(
        reverse("tasks-reminder-add", args=[dated.id]),
        {"due_date": "2030-03-04", "amount": 1, "unit": "days", "time": "09:00"},
    )
    html = response.content.decode()
    assert OPEN in html
    assert '<span class="form-more-hint">1</span>' in html

    reminder = TaskReminder.objects.get(task=dated)
    response = client.post(
        reverse("tasks-reminder-delete", args=[dated.id, reminder.id]),
        {"due_date": "2030-03-04"},
    )
    html = response.content.decode()
    assert OPEN in html
    assert "form-more-hint" not in html


def test_notifications_stay_folded_when_the_due_date_or_time_changes(client, dated):
    response = client.get(
        reverse("tasks-reminders", args=[dated.id]),
        {"due_date": "2030-03-05", "due_time": "10:00"},
    )
    assert OPEN not in response.content.decode()
