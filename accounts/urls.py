from django.urls import path

from .decorators import admin_required
from .views import SignUpView

urlpatterns = [
    # An admin's alone: accounts are made by an admin (here, or in Settings
    # under Users), not by whoever finds the page
    path("signup/", admin_required(SignUpView.as_view()), name="signup"),
]
