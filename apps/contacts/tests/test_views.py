import pytest
from django.shortcuts import get_object_or_404
from django.urls import reverse
from pytest_django.asserts import assertTemplateUsed

from accounts.models import CustomUser
from apps.contacts.models import Contact

pytestmark = pytest.mark.django_db


def test_index(client, folder1, contact):
    response = client.get("/contacts/")
    assert response.status_code == 200

    response = client.get(reverse("contacts"))
    assert response.status_code == 200

    # no selected folder
    response = client.get(reverse("contacts"))
    assertTemplateUsed(response, "contacts/content.html")
    assert not response.context["contacts"]

    # folder selected
    response = client.get(f"/folders/{folder1.id}/contacts")
    response = client.get(reverse("contacts"))
    assert response.context["contacts"]


def test_select(client, user, folder1, contact):
    response = client.get(f"/contacts/{contact.id}")
    assert response.status_code == 302
    user = get_object_or_404(CustomUser, pk=user.id)
    assert user.contacts_contact == contact.id


def test_choosing_a_folder_keeps_the_folder_list(client, folder1, contact):
    """The answer to choosing a folder draws the folder list again beside
    the contacts, and it has the folders in it"""
    response = client.get(
        reverse("folder-select-htmx", kwargs={"id": folder1.id, "page": "contacts"})
    )
    assert response.status_code == 200
    html = response.content.decode()
    assert 'id="folder-tree-container"' in html
    assert f'id="folder-{folder1.id}"' in html and folder1.name in html


def test_form_get(client, contact):
    """The form opens in a dialog, empty to add a contact and filled to
    edit one"""
    response = client.get("/contacts/form-htmx")
    assert response.status_code == 200
    assertTemplateUsed(response, "contacts/modal-form.html")

    response = client.get(f"/contacts/{contact.id}/form-htmx")
    assert response.status_code == 200
    assertTemplateUsed(response, "contacts/modal-form.html")
    assert response.context["form"].instance == contact


def test_form_add(client, user):
    data = {
        "name": "Stacey McReynolds",
        "company": "",
        "address": "170 Ivy Glen Circle\r\nAvondale Estates, GA 30002",
        "phone1": "404.273.4347",
        "phone1_label": "Work",
        "phone2": "404.477.4217",
        "phone2_label": "Work",
        "phone3": "",
        "phone3_label": "Work",
        "email": "donothave@gmail.com",
        "website": "",
        "map": "",
        "notes": "",
    }

    response = client.post("/contacts/form-htmx", data)
    assert response.status_code == 204

    # the new contact is the user's, and the one now shown
    found = Contact.objects.get(name="Stacey McReynolds")
    user.refresh_from_db()
    assert found.user == user
    assert user.contacts_contact == found.id


def test_form_edit(client, user, folder1, contact):
    data = {
        "folder": folder1.id,
        "name": "Descartes",
        "phone1": "440.500.6000",
    }
    response = client.post(f"/contacts/{contact.id}/form-htmx", data)
    assert response.status_code == 204
    contact.refresh_from_db()
    assert contact.name == "Descartes" and contact.folder == folder1

    # the saved contact's folder is the one now open
    user.refresh_from_db()
    assert user.contacts_folder == folder1.id


def test_form_refuses_a_bad_number(client, contact):
    data = {"name": "Descartes", "phone1": "12"}
    response = client.post(f"/contacts/{contact.id}/form-htmx", data)
    assert response.status_code == 200
    assert "valid 10-digit" in response.content.decode()
    contact.refresh_from_db()
    assert contact.name != "Descartes"


def test_delete(client, contact):
    response = client.get(f"/contacts/{contact.id}/delete")
    assert response.status_code == 302
    found = Contact.objects.filter(name="Schopenhauer").exists()
    assert not found
