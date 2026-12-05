from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import CustomUser
from apps.folders.folders import (
    get_accessible_folder_ids,
    get_folders_for_page,
    select_folder,
    toggle_home,
)
from apps.folders.models import Folder


def _remove_folder(user, folder, page):
    """Delete the user's own folder, or take them off one shared with
    them; either way it is no longer the folder they have open."""
    attr = f"{page}_folder"
    if getattr(user, attr) == folder.id:
        setattr(user, attr, 0)
        user.save()
    if folder.user == user:
        folder.delete()
    else:
        folder.editors.remove(user)


def _redirect_page(page):
    """Redirect to the correct URL for a page, handling namespaced URLs."""
    if page == "notes":
        return redirect("notes:index")
    return redirect(page)


@login_required
def select(request, id, page):
    """Select a folder for display, redirect to index if that folder's page.

    Args:
        id (int): a Folder instance id
        page (int): the page to which the folder belongs

    """
    user = request.user
    setattr(user, page + "_folder", id)
    user.save()
    request.session.pop(f"{page}_all", None)
    return _redirect_page(page)


@login_required
def insert(request, page):
    """Add a new folder.

    Args:
        page(str): the page to which the folder belongs

    Notes:
        Only accepts post requests

    """
    user = request.user
    folder = Folder()
    folder.user = user
    folder.page = page

    folder.name = request.POST.get("name", "").strip()
    if not folder.name:
        return _redirect_page(page)

    folder.save()

    return _redirect_page(page)


@login_required
def update(request, id, page):
    """Edit a folder.

    Args:
        id (str): a Folder instance id
        page (str): the page to which the folder belongs

    Notes:
        Only accepts post requests

    """
    user = request.user

    accessible_ids = get_accessible_folder_ids(user, page)
    try:
        folder = Folder.objects.filter(pk=id, id__in=accessible_ids).get()
    except ObjectDoesNotExist:
        raise Http404("Record not found.")

    if folder.user == user:
        folder.name = request.POST.get("name", folder.name).strip()
        folder.save()

    return _redirect_page(page)


@login_required
def delete(request, id, page):
    """Delete a folder or remove from sharing.

    Args:
        id (int): a Folder instance id
        page (str): the page to which the delete function should redirect

    Notes:
        For owners: deletes the folder
        For shared recipients: removes themselves from the folder's editors

    """
    user = request.user

    accessible_ids = get_accessible_folder_ids(user, page)
    try:
        folder = Folder.objects.filter(pk=id, id__in=accessible_ids).get()
    except ObjectDoesNotExist:
        raise Http404("Record not found.")

    _remove_folder(user, folder, page)

    return _redirect_page(page)


@login_required
def home(request, id, page):
    """Add a folder to the home page.

    Args:
        id (int): a Folder instance id
        page (str): the page to which function should redirect

    """

    # The owner's alone: a shared folder stays where its owner put it
    toggle_home(get_object_or_404(Folder, pk=id, user=request.user))
    return _redirect_page(page)


@login_required
def share(request, id, page):
    """Manage sharing for a folder.

    Args:
        id (int): a Folder instance id
        page (str): the page to which the folder belongs
    """
    try:
        folder = Folder.objects.filter(user=request.user, pk=id).get()
    except ObjectDoesNotExist:
        raise Http404("Record not found.")

    if request.method == "POST":
        user_id = request.POST.get("user_id")
        action = request.POST.get("action")

        if user_id and action:
            try:
                target_user = CustomUser.objects.get(pk=user_id)
                if action == "add":
                    folder.editors.add(target_user)
                elif action == "remove":
                    folder.editors.remove(target_user)
                return JsonResponse({"status": "success"})
            except CustomUser.DoesNotExist:
                return JsonResponse({"status": "error", "message": "User not found"})

    all_users = CustomUser.objects.exclude(pk=request.user.pk)
    current_editors = folder.editors.all()
    available_users = all_users.exclude(
        pk__in=current_editors.values_list("pk", flat=True)
    )

    context = {
        "folder": folder,
        "page": page,
        "current_editors": current_editors,
        "available_users": available_users,
    }

    return render(request, "folders/share.html", context)


# HTMX Views


def _get_folder_context(request, page):
    """Helper to build context for folder list partial."""
    user = request.user
    context = {
        "page": page,
        "folders": get_folders_for_page(request, page),
        "selected_folder": select_folder(request, page),
    }

    # Compute inbox count (items with no folder assigned)
    if page == "tasks":
        from apps.tasks.models import Task

        base_qs = Task.objects.filter(user=user, is_recurring=False, archived=False)
        context["all_count"] = base_qs.count()
        context["inbox_count"] = base_qs.filter(folder__isnull=True).count()
        context["tasks_folder_all"] = request.session.get("tasks_all", False)
    elif page == "favorites":
        from apps.favorites.models import Favorite

        base_qs = Favorite.objects.filter(user=user)
        context["all_count"] = base_qs.count()
        context["inbox_count"] = base_qs.filter(folder__isnull=True).count()
        context["favorites_folder_all"] = request.session.get("favorites_all", False)
    elif page == "notes":
        from apps.notes.models import Note

        base_qs = Note.objects.filter(user=user)
        context["all_count"] = base_qs.count()
        context["inbox_count"] = base_qs.filter(folder__isnull=True).count()
        context["notes_folder_all"] = request.session.get("notes_all", False)
    elif page == "contacts":
        from apps.contacts.models import Contact

        base_qs = Contact.objects.filter(user=user)
        context["all_count"] = base_qs.count()
        context["inbox_count"] = base_qs.filter(folder__isnull=True).count()
        context["contacts_folder_all"] = request.session.get("contacts_all", False)

    return context


@login_required
def folder_tree(request):
    """Return folder list partial for htmx."""
    page = request.GET.get("page", "tasks")
    context = _get_folder_context(request, page)
    return render(request, "folders/tree.html", context)


@login_required
def select_htmx(request, id, page):
    """Select folder via htmx and return updated task list."""
    user = request.user
    setattr(user, page + "_folder", id)
    user.save()

    if page == "tasks":
        from apps.tasks.views import _get_task_list_context

        request.session.pop("tasks_all", None)

        context = _get_task_list_context(request)
        return render(request, "tasks/tasks-with-folders-oob.html", context)

    elif page == "favorites":
        from apps.favorites.views import _get_favorites_list_context

        request.session.pop("favorites_all", None)

        context = _get_favorites_list_context(request)
        return render(request, "favorites/favorites-with-folders-oob.html", context)

    elif page == "contacts":
        from apps.contacts.views import _get_contacts_context

        request.session.pop("contacts_all", None)

        context = _get_contacts_context(request)
        return render(request, "contacts/contacts-with-folders-oob.html", context)

    elif page == "notes":
        from apps.notes.views import _get_notes_list_context

        request.session.pop("notes_all", None)

        context = _get_notes_list_context(request)
        return render(request, "notes/notes-with-folders-oob.html", context)

    return _redirect_page(page)


# The Manage folders dialog


FOLDERS_CHANGED = "folders-changed"

# The pages that keep folders, and what each calls the things in one
PAGES = {
    "tasks": "task",
    "notes": "note",
    "contacts": "contact",
    "favorites": "favorite",
}

# The pages whose folders the home page can show
HOME_PAGES = {"tasks", "favorites"}

NAME_LENGTH = Folder._meta.get_field("name").max_length


def _items(page):
    """The model of what a page's folders hold."""
    if page == "tasks":
        from apps.tasks.models import Task

        return Task
    if page == "notes":
        from apps.notes.models import Note

        return Note
    if page == "contacts":
        from apps.contacts.models import Contact

        return Contact
    from apps.favorites.models import Favorite

    return Favorite


def _manager_context(request, page, error=None, new_name="", focus_add=False):
    if page not in PAGES:
        raise Http404("No such page.")
    return {
        "page": page,
        "noun": PAGES[page],
        "folders": get_folders_for_page(request, page),
        "can_home": page in HOME_PAGES,
        "error": error,
        "new_name": new_name,
        "focus_add": focus_add,
    }


def _manager(request, page, **kwargs):
    """The dialog's list, redrawn in place."""
    context = _manager_context(request, page, **kwargs)
    return render(request, "folders/manage-list.html", context)


def _changed(response):
    """Tell the dialog something changed, so closing it reloads the page."""
    response["HX-Trigger"] = FOLDERS_CHANGED
    return response


def _accessible_folder(request, id, page):
    """A folder of this page that the user owns or shares, or a 404."""
    if page not in PAGES:
        raise Http404("No such page.")
    accessible_ids = get_accessible_folder_ids(request.user, page)
    folder = Folder.objects.filter(pk=id, id__in=accessible_ids).first()
    if folder is None:
        raise Http404("Record not found.")
    return folder


@login_required
def manage(request, page):
    """The Manage folders dialog."""
    return render(request, "folders/manage.html", _manager_context(request, page))


@login_required
@require_POST
def manage_add(request, page):
    if page not in PAGES:
        raise Http404("No such page.")
    name = request.POST.get("name", "").strip()
    if not name:
        return _manager(request, page, error="Give the folder a name.", focus_add=True)
    if len(name) > NAME_LENGTH:
        return _manager(
            request, page, error="That name is too long.", new_name=name, focus_add=True
        )
    Folder.objects.create(user=request.user, page=page, name=name)
    # The box stays ready for the next one
    return _changed(_manager(request, page, focus_add=True))


@login_required
@require_POST
def manage_rename(request, id, page):
    """Rename a folder: its owner's alone."""
    folder = _accessible_folder(request, id, page)
    if folder.user != request.user:
        raise Http404("Record not found.")
    name = request.POST.get("name", "").strip()
    if not name or len(name) > NAME_LENGTH:
        return _manager(
            request, page, error="A folder's name can't be empty or too long."
        )
    if name == folder.name:
        return _manager(request, page)
    folder.name = name
    folder.save()
    return _changed(_manager(request, page))


@login_required
@require_POST
def manage_home(request, id, page):
    """Put a folder on the home page or take it off: its owner's alone."""
    if page not in HOME_PAGES:
        raise Http404("No such page.")
    toggle_home(get_object_or_404(Folder, pk=id, user=request.user, page=page))
    return _changed(_manager(request, page))


@login_required
@require_POST
def manage_delete(request, id, page):
    """Delete a folder, or leave one that is shared with the user. What
    the owner keeps in a deleted folder moves to another of their folders
    (move_to), or to the Inbox; what anyone else keeps there goes to
    their own Inbox."""
    user = request.user
    folder = _accessible_folder(request, id, page)

    if folder.user == user:
        move_to = request.POST.get("move_to")
        if move_to:
            target = Folder.objects.filter(pk=move_to, user=user, page=page)
            target = target.exclude(pk=folder.pk).first()
            if target is None:
                return _manager(request, page, error="That folder is gone.")
            _items(page).objects.filter(folder=folder, user=user).update(folder=target)
    _remove_folder(user, folder, page)
    return _changed(_manager(request, page))
