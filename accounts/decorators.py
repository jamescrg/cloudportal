from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def admin_required(view):
    """For a view that only an admin may use (a user whose role is Admin):
    anyone else who is signed in is refused, and anyone who is not is sent
    to sign in. Hiding a page's link is not enough to keep it."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.role != "ADMIN":
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return login_required(wrapped)
