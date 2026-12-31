import pytest
from django.urls import reverse
from pytest_django.asserts import assertTemplateUsed

from accounts.models import CustomUser
from apps.tasks.models import Task

pytestmark = pytest.mark.django_db(transaction=True, reset_sequences=True)


# ------------------------------------
# urls and templates
# ------------------------------------


def test_content(client, user, tasks, folders):
    task = tasks[0]
    expectedValues = {
        "user": user,
        "folder": folders[0],
        "title": "Take out trash",
        "status": 0,
    }
    for key, val in expectedValues.items():
        assert getattr(task, key) == val


def test_string(client, tasks):
    task = tasks[0]
    assert str(task) == f"{task.title} : {task.id}"


# ------------------------------------
# task functionality
# ------------------------------------


def test_index(client):
    response = client.get("/tasks/")
    assert response.status_code == 200

    response = client.get(reverse("tasks"))
    assert response.status_code == 200

    response = client.get(reverse("tasks"))
    assertTemplateUsed(response, "tasks/content.html")


def test_status(client, task):
    response = client.get(f"/tasks/{task.id}/complete")
    assert response.status_code == 302
    task = Task.objects.filter(pk=task.id).get()
    assert task.status == 1


@pytest.mark.parametrize(
    "path",
    [
        "/tasks/{id}/complete",
        "/tasks/{id}/complete/home",
        "/tasks/{id}/status",
        "/tasks/{id}/edit",
        "/tasks/{id}/form",
        "/tasks/{id}/priority?priority=1",
    ],
)
def test_another_users_task_is_not_found(client, user, path):
    other = CustomUser.objects.create_user("Rex", "rex@example.com", "fetch")
    theirs = Task.objects.create(user=other, title="Theirs", priority=3)
    url = path.format(id=theirs.id)

    assert client.get(url).status_code == 404
    assert client.post(url, {"title": "Mine now", "priority": 1}).status_code == 404
    theirs.refresh_from_db()
    assert (theirs.user, theirs.title, theirs.status, theirs.priority) == (
        other,
        "Theirs",
        0,
        3,
    )


@pytest.fixture
def shared_task(user):
    """Another user's task in a folder of theirs that is shared with the
    signed-in user, as a grocery list two people add to."""
    from apps.folders.models import Folder

    other = CustomUser.objects.create_user("Rex", "rex@example.com", "fetch")
    folder = Folder.objects.create(user=other, page="tasks", name="Groceries")
    folder.editors.add(user)
    return Task.objects.create(user=other, folder=folder, title="Oat milk")


def test_a_shared_folders_task_can_be_checked_off(client, shared_task):
    assert client.post(f"/tasks/{shared_task.id}/status").status_code == 200
    shared_task.refresh_from_db()
    assert shared_task.status == 1


def test_a_shared_folders_task_opens_and_saves_and_stays_its_owners(
    client, shared_task
):
    owner = shared_task.user
    path = f"/tasks/{shared_task.id}/form"
    assert client.get(path).status_code == 200

    data = {
        "title": "Oat milk, two",
        "folder": shared_task.folder_id,
        "status": 0,
        "priority": shared_task.priority,
    }
    assert client.post(path, data).status_code == 204
    shared_task.refresh_from_db()
    assert shared_task.title == "Oat milk, two"
    assert shared_task.user == owner


def test_a_task_in_a_folder_no_longer_shared_is_not_found(client, user, shared_task):
    shared_task.folder.editors.remove(user)
    assert client.post(f"/tasks/{shared_task.id}/status").status_code == 404
    assert client.get(f"/tasks/{shared_task.id}/form").status_code == 404


def test_add_data(user, client, folder):
    data = {
        "user": user,
        "folder_id": folder.id,
        "title": "Sweep garage",
    }
    response = client.post("/tasks/add", data)
    assert response.status_code == 302
    found = Task.objects.filter(folder=folder).exists()
    assert found


def test_edit(client, task):
    response = client.get(f"/tasks/{task.id}/edit")
    assert response.status_code == 200
    assert response.context["page"] == "tasks"
    assertTemplateUsed(response, "tasks/content.html")


def test_edit_data(user, client, folder, task):
    data = {
        "user": user,
        "folder_id": folder.id,
        "title": "Sweep garage",
        "priority": 5,
        "status": 0,
        "archived": False,
    }
    response = client.post(f"/tasks/{task.id}/edit", data)
    assert response.status_code == 302
    found = Task.objects.filter(title="Sweep garage").exists()
    assert found


def test_clear(client, tasks, folder):
    # Select the folder so clear operates on it
    client.get(f"/folders/{folder.id}/tasks")
    Task.objects.filter(folder=folder).update(status=1)
    client.get("/tasks/clear")
    assert not Task.objects.filter(folder=folder, archived=False).exists()
    assert Task.objects.filter(folder=folder, archived=True).exists()


def test_form_priority_by_level(client, task):
    """The edit dialog offers priority by its named levels, the level a
    task's own number falls in offering that number, so it saves unchanged."""
    task.priority = 4
    task.save()
    response = client.get(f"/tasks/{task.id}/form")
    choices = list(response.context["form"].fields["priority"].widget.choices)
    assert choices == [
        (1, "Highest"),
        (3, "High"),
        (4, "Normal"),
        (8, "Low"),
        (10, "Lowest"),
    ]


def test_status_and_archived_are_selects(client, task):
    """Status and Archived are chosen from selects in the dialog, where
    each was a switch."""
    html = client.get(f"/tasks/{task.id}/form").content.decode()
    assert '<select name="status"' in html
    assert '<select name="archived"' in html
    assert 'role="switch"' not in html
    for choice in ("Pending", "Completed"):
        assert f">{choice}</option>" in html


def test_status_and_archived_are_saved(client, task):
    """The selects send 1 for Completed and True for archived."""
    data = {"title": task.title, "priority": 5, "status": "1", "archived": "True"}
    response = client.post(f"/tasks/{task.id}/form", data)
    assert response.status_code == 204
    task.refresh_from_db()
    assert task.status == 1
    assert task.archived is True
