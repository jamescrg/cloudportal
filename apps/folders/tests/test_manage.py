"""The Manage folders dialog: adding, renaming, putting on the home page
and deleting a page's folders in place."""

import pytest
from django.urls import reverse

from accounts.models import CustomUser
from apps.favorites.models import Favorite
from apps.folders.models import Folder
from apps.tasks.models import Task

pytestmark = pytest.mark.django_db


def page_of(client, page="favorites"):
    return client.get(reverse("folder-manage", args=[page])).content.decode()


def test_the_dialog_lists_the_pages_folders_with_their_counts(client, user, folder):
    Favorite.objects.create(user=user, folder=folder, name="A", url="https://a.example")
    Folder.objects.create(user=user, page="notes", name="Elsewhere")

    html = page_of(client)
    assert "Manage Folders" in html and "Main" in html and "1 favorite" in html
    assert "Elsewhere" not in html
    assert reverse("folder-share", args=[folder.id, "favorites"]) in html


def test_a_page_that_keeps_no_folders_has_no_dialog(client):
    assert client.get(reverse("folder-manage", args=["weather"])).status_code == 404
    url = reverse("folder-manage-add", args=["weather"])
    assert client.post(url, {"name": "Rain"}).status_code == 404
    assert not Folder.objects.exists()


def test_the_folder_list_opens_the_dialog_and_shows_plain_counts(client, user, folder):
    Favorite.objects.create(user=user, folder=folder, name="A", url="https://a.example")
    html = client.get(reverse("favorites")).content.decode()
    assert reverse("folder-manage", args=["favorites"]) in html
    assert '<span class="folder-count">1</span>' in html
    assert (
        "dropdown-menu" not in html.split('class="card folders"')[1].split("</ul>")[0]
    )


def test_adding_a_folder(client, user):
    url = reverse("folder-manage-add", args=["tasks"])
    response = client.post(url, {"name": "  Errands "})
    assert response["HX-Trigger"] == "folders-changed"
    folder = Folder.objects.get()
    assert (folder.name, folder.page, folder.user) == ("Errands", "tasks", user)
    assert "Errands" in response.content.decode()


def test_a_folder_needs_a_name_that_fits(client):
    url = reverse("folder-manage-add", args=["tasks"])
    response = client.post(url, {"name": "  "})
    assert "Give the folder a name." in response.content.decode()
    assert "HX-Trigger" not in response

    response = client.post(url, {"name": "x" * 51})
    assert "too long" in response.content.decode()
    assert not Folder.objects.exists()


def test_adding_is_a_post(client):
    url = reverse("folder-manage-add", args=["tasks"])
    assert client.get(url, {"name": "Errands"}).status_code == 405


def test_renaming_a_folder(client, folder):
    url = reverse("folder-manage-rename", args=[folder.id, "favorites"])
    response = client.post(url, {"name": "Reading"})
    assert response["HX-Trigger"] == "folders-changed"
    folder.refresh_from_db()
    assert folder.name == "Reading"

    # the same name again changes nothing, an empty one is refused
    assert "HX-Trigger" not in client.post(url, {"name": "Reading"})
    assert "be empty or too long" in client.post(url, {"name": ""}).content.decode()
    folder.refresh_from_db()
    assert folder.name == "Reading"


def test_a_folder_goes_on_the_home_page_and_comes_off(client, folder):
    url = reverse("folder-manage-home", args=[folder.id, "favorites"])
    assert "Remove Main from Home" in client.post(url).content.decode()
    folder.refresh_from_db()
    assert folder.home_column == 1

    assert "Add Main to Home" in client.post(url).content.decode()
    folder.refresh_from_db()
    assert not folder.home_column


def test_only_tasks_and_favorites_go_on_the_home_page(client, user):
    folder = Folder.objects.create(user=user, page="notes", name="Journal")
    assert "Home" not in page_of(client, "notes")
    url = reverse("folder-manage-home", args=[folder.id, "notes"])
    assert client.post(url).status_code == 404


def test_deleting_a_folder_leaves_its_things_in_the_inbox(client, user, folder):
    kept = Favorite.objects.create(
        user=user, folder=folder, name="A", url="https://a.example"
    )
    user.favorites_folder = folder.id
    user.save()

    url = reverse("folder-manage-delete", args=[folder.id, "favorites"])
    response = client.post(url)
    assert response["HX-Trigger"] == "folders-changed"
    assert not Folder.objects.exists()
    kept.refresh_from_db()
    user.refresh_from_db()
    assert kept.folder is None and user.favorites_folder == 0


def test_deleting_a_folder_can_move_its_things_to_another(client, user):
    old = Folder.objects.create(user=user, page="tasks", name="Old")
    new = Folder.objects.create(user=user, page="tasks", name="New")
    current = Task.objects.create(user=user, folder=old, title="Current")
    # an archived task is not in the folder's count, and moves all the same
    archived = Task.objects.create(user=user, folder=old, title="Done", archived=True)

    html = page_of(client, "tasks")
    assert "Its 1 task moves to" in html

    url = reverse("folder-manage-delete", args=[old.id, "tasks"])
    client.post(url, {"move_to": new.id})
    assert not Folder.objects.filter(pk=old.id).exists()
    for task in (current, archived):
        task.refresh_from_db()
        assert task.folder == new


def test_things_do_not_move_to_a_folder_of_another_page(client, user, folder):
    kept = Favorite.objects.create(
        user=user, folder=folder, name="A", url="https://a.example"
    )
    other = Folder.objects.create(user=user, page="tasks", name="Tasks")
    url = reverse("folder-manage-delete", args=[folder.id, "favorites"])
    response = client.post(url, {"move_to": other.id})
    assert "That folder is gone." in response.content.decode()
    kept.refresh_from_db()
    assert kept.folder == folder


def test_a_shared_folder_can_only_be_left(client, user):
    owner = CustomUser.objects.create_user("Olive", "olive@example.com", "pw")
    shared = Folder.objects.create(user=owner, page="tasks", name="Household")
    shared.editors.add(user)
    theirs = Task.objects.create(user=owner, folder=shared, title="Bins")

    html = page_of(client, "tasks")
    assert "Household" in html and "shared by Olive" in html
    assert reverse("folder-manage-rename", args=[shared.id, "tasks"]) not in html
    assert reverse("folder-share", args=[shared.id, "tasks"]) not in html

    url = reverse("folder-manage-rename", args=[shared.id, "tasks"])
    assert client.post(url, {"name": "Mine now"}).status_code == 404

    own = Folder.objects.create(user=user, page="tasks", name="Own")
    url = reverse("folder-manage-delete", args=[shared.id, "tasks"])
    client.post(url, {"move_to": own.id})
    shared.refresh_from_db()
    theirs.refresh_from_db()
    assert shared.name == "Household" and not shared.editors.exists()
    assert theirs.folder == shared
