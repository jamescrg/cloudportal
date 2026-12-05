"""What one signed-in user may not do to another's, or to the site.

Each test signs in a stranger: an ordinary account with nothing in it,
such as one handed to someone outside to try the site with. The owner is
another ordinary user, with a folder, a favorite, a contact and a task.
"""

import json

import pytest
from django.urls import reverse

from accounts.models import CustomUser
from apps.contacts.models import Contact
from apps.favorites.models import Favorite
from apps.folders.models import Folder
from apps.notes.models import Note
from apps.tasks.models import Task

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner():
    return CustomUser.objects.create_user("owner", password="pw")


@pytest.fixture
def stranger(client):
    user = CustomUser.objects.create_user("stranger", password="pw")
    client.force_login(user)
    return user


@pytest.fixture
def admin(client):
    user = CustomUser.objects.create_user("boss", password="pw", role="ADMIN")
    client.force_login(user)
    return user


# --- the Users pages and the lab are an admin's ------------------------------


USER_PAGES = [
    ("settings-users", {}),
    ("settings-user-list", {}),
    ("settings-user-filter", {}),
    ("settings-add-user", {}),
]


@pytest.mark.parametrize("name,kwargs", USER_PAGES)
def test_the_users_pages_refuse_an_ordinary_user(client, stranger, name, kwargs):
    assert client.get(reverse(name, kwargs=kwargs)).status_code == 403


@pytest.mark.parametrize("name,kwargs", USER_PAGES)
def test_the_users_pages_open_to_an_admin(client, admin, name, kwargs):
    assert client.get(reverse(name, kwargs=kwargs)).status_code == 200


def test_an_ordinary_user_cannot_make_an_admin_or_turn_an_account_off(
    client, stranger, owner
):
    url = f"/settings/users/change-role/{stranger.id}/ADMIN/"
    assert client.get(url).status_code == 403
    assert client.post(url).status_code == 403
    url = f"/settings/users/switch-status/{owner.id}/"
    assert client.post(url).status_code == 403
    assert client.post(f"/settings/users/edit/{owner.id}/").status_code == 403
    client.post(
        reverse("settings-add-user"),
        {"username": "second", "password": "pw", "role": "ADMIN"},
    )

    stranger.refresh_from_db()
    owner.refresh_from_db()
    assert stranger.role == "USER"
    assert owner.is_active
    assert not CustomUser.objects.filter(username="second").exists()


def test_an_admin_can_still_change_a_role(client, admin, owner):
    client.post(f"/settings/users/change-role/{owner.id}/ADMIN/")
    owner.refresh_from_db()
    assert owner.role == "ADMIN"


@pytest.mark.parametrize("name", ["lab", "email-test", "sms-test"])
def test_the_lab_refuses_an_ordinary_user(client, stranger, name):
    assert client.get(reverse(name)).status_code == 403
    assert client.post(reverse(name), {"recipient": "+15550100"}).status_code == 403


def test_signed_out_the_users_page_asks_for_a_sign_in(client):
    response = client.get(reverse("settings-users"))
    assert response.status_code == 302 and "login" in response.url


# --- another user's favorites ------------------------------------------------


@pytest.fixture
def favorite(owner):
    folder = Folder.objects.create(user=owner, page="favorites", name="Mine")
    return Favorite.objects.create(
        user=owner, folder=folder, name="Bank", url="https://bank.example"
    )


def test_anothers_favorite_cannot_be_read_or_taken(client, stranger, favorite):
    for name in ("favorites-edit", "favorites-form-edit"):
        url = reverse(name, args=[favorite.id])
        assert client.get(url).status_code == 404
        response = client.post(url, {"name": "Taken", "url": "https://evil.example"})
        assert response.status_code == 404

    favorite.refresh_from_db()
    assert favorite.user.username == "owner" and favorite.name == "Bank"


def test_anothers_favorite_cannot_be_put_on_or_off_their_home_page(
    client, stranger, favorite
):
    for name in ("favorites-home", "favorites-home-htmx"):
        assert client.get(reverse(name, args=[favorite.id])).status_code == 404
    favorite.refresh_from_db()
    assert not favorite.home_rank


def test_a_favorite_cannot_be_put_in_anothers_folder(client, stranger, favorite):
    """Their home page shows a folder's favorites whoever saved them"""
    theirs = favorite.folder_id
    data = {"name": "Planted", "url": "https://evil.example", "folder": theirs}
    client.post(reverse("favorites-add"), data)
    client.post(reverse("favorites-form"), data)
    assert not Favorite.objects.filter(folder_id=theirs, user=stranger).exists()

    own = Favorite.objects.create(user=stranger, name="Own", url="https://a.example")
    response = client.post(
        reverse("favorites-bulk-move-folder"),
        json.dumps({"favorite_ids": [own.id], "folder_id": theirs}),
        content_type="application/json",
    )
    assert response.status_code == 404
    own.refresh_from_db()
    assert own.folder_id is None


def test_ones_own_favorites_still_move_between_ones_own_folders(client, stranger):
    folder = Folder.objects.create(user=stranger, page="favorites", name="Own")
    own = Favorite.objects.create(user=stranger, name="Own", url="https://a.example")
    post = lambda folder_id: client.post(  # noqa: E731
        reverse("favorites-bulk-move-folder"),
        json.dumps({"favorite_ids": [own.id], "folder_id": folder_id}),
        content_type="application/json",
    )
    assert post(folder.id).status_code == 204
    own.refresh_from_db()
    assert own.folder_id == folder.id
    assert post(None).status_code == 204
    own.refresh_from_db()
    assert own.folder_id is None


# --- another user's folders --------------------------------------------------


def test_anothers_folder_cannot_be_put_on_or_off_their_home_page(
    client, stranger, favorite
):
    folder = favorite.folder
    url = reverse("folder-home", args=[folder.id, "favorites"])
    assert client.get(url).status_code == 404
    url = reverse("folder-manage-home", args=[folder.id, "favorites"])
    assert client.post(url).status_code == 404
    folder.refresh_from_db()
    assert not folder.home_column


def test_anothers_folder_cannot_be_renamed_deleted_or_emptied_into(
    client, stranger, favorite
):
    folder = favorite.folder
    args = [folder.id, "favorites"]
    url = reverse("folder-manage-rename", args=args)
    assert client.post(url, {"name": "Taken"}).status_code == 404
    assert client.post(reverse("folder-manage-delete", args=args)).status_code == 404

    # nor can one's own things be moved into it by deleting one's own folder
    own = Folder.objects.create(user=stranger, page="favorites", name="Own")
    mine = Favorite.objects.create(
        user=stranger, folder=own, name="Mine", url="https://mine.example"
    )
    url = reverse("folder-manage-delete", args=[own.id, "favorites"])
    assert client.post(url, {"move_to": folder.id}).status_code == 200
    mine.refresh_from_db()
    assert mine.folder == own

    folder.refresh_from_db()
    assert folder.name == "Mine" and "Mine" not in client.get(
        reverse("folder-manage", args=["favorites"])
    ).content.decode().replace("Mine.example", "")


def test_a_user_cannot_share_anothers_task_folder_with_themselves(
    client, stranger, owner
):
    folder = Folder.objects.create(user=owner, page="tasks", name="Work")
    url = reverse("folder-add-editor", args=[folder.id, stranger.id])
    assert client.get(url).status_code == 404
    assert not folder.editors.exists()

    folder.editors.add(owner)
    url = reverse("folder-remove-editor", args=[folder.id, owner.id])
    assert client.get(url).status_code == 404
    assert folder.editors.count() == 1


def test_a_task_cannot_be_added_to_anothers_folder(client, stranger, owner):
    folder = Folder.objects.create(user=owner, page="tasks", name="Work")
    for name in ("tasks-add", "tasks-add-htmx"):
        client.post(reverse(name), {"title": "planted", "folder_id": folder.id})
    assert not Task.objects.filter(folder=folder).exists()
    # the task is still made, outside any folder
    assert Task.objects.filter(user=stranger, folder__isnull=True).exists()


def test_a_task_can_be_added_to_a_folder_shared_with_the_user(client, stranger, owner):
    folder = Folder.objects.create(user=owner, page="tasks", name="Shared")
    folder.editors.add(stranger)
    client.post(reverse("tasks-add-htmx"), {"title": "ours", "folder_id": folder.id})
    assert Task.objects.filter(folder=folder, user=stranger).exists()


def test_notes_cannot_be_moved_into_anothers_folder(client, stranger, owner):
    folder = Folder.objects.create(user=owner, page="notes", name="Private")
    note = Note.objects.create(user=stranger, title="Own")
    response = client.post(
        reverse("notes:bulk-move-folder"),
        json.dumps({"note_ids": [note.id], "folder_id": folder.id}),
        content_type="application/json",
    )
    assert response.status_code == 404
    note.refresh_from_db()
    assert note.folder_id is None


# --- another user's contacts -------------------------------------------------


@pytest.fixture
def contact(owner):
    return Contact.objects.create(user=owner, name="Dr. Private")


def test_anothers_contact_is_not_shown(client, stranger, contact):
    url = reverse("contacts-form-htmx-edit", args=[contact.id])
    assert client.get(url).status_code == 404
    html = client.get(reverse("contacts-google-list")).content.decode()
    assert "Dr. Private" not in html

    # nor when the user's selected contact is set to another's
    stranger.contacts_contact = contact.id
    stranger.save()
    assert "Dr. Private" not in client.get(reverse("contacts")).content.decode()


def test_anothers_contact_is_not_sent_to_or_taken_from_google(
    client, stranger, contact
):
    url = reverse("contacts-google-toggle", args=[contact.id])
    assert client.get(url).status_code == 404


# --- signing up --------------------------------------------------------------

SIGNUP = {
    "username": "newcomer",
    "email": "newcomer@example.com",
    "password1": "a-long-enough-pass-9",
    "password2": "a-long-enough-pass-9",
}


def test_nobody_signs_themselves_up(client):
    response = client.get(reverse("signup"))
    assert response.status_code == 302 and "login" in response.url
    client.post(reverse("signup"), SIGNUP)
    assert not CustomUser.objects.filter(username="newcomer").exists()


def test_an_ordinary_user_cannot_sign_another_up(client, stranger):
    assert client.get(reverse("signup")).status_code == 403
    assert client.post(reverse("signup"), SIGNUP).status_code == 403
    assert not CustomUser.objects.filter(username="newcomer").exists()


def test_an_admin_can_sign_a_user_up(client, admin):
    assert client.get(reverse("signup")).status_code == 200
    client.post(reverse("signup"), SIGNUP)
    assert CustomUser.objects.filter(username="newcomer", role="USER").exists()
