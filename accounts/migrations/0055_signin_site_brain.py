"""A second sibling site that signs in with a CloudPortal account
(accounts/signin.py): the working-memory exercises at
brain.cloud-portal.net. An OAuth client of the site like the packing lists
(0054): public, signing in by authorization code, sent back to its own
address and nowhere else, with no consent page."""

from django.db import migrations

SITES = {"brain": ("Brain", "https://brain.cloud-portal.net/oauth")}


def add_clients(apps, schema_editor):
    Application = apps.get_model("oauth2_provider", "Application")
    for client_id, (name, redirect_uri) in SITES.items():
        Application.objects.get_or_create(
            client_id=client_id,
            defaults={
                "name": name,
                "client_type": "public",
                "authorization_grant_type": "authorization-code",
                "redirect_uris": redirect_uri,
                "client_secret": "",
                "hash_client_secret": False,
                "skip_authorization": True,
                "algorithm": "",
            },
        )


def remove_clients(apps, schema_editor):
    Application = apps.get_model("oauth2_provider", "Application")
    Application.objects.filter(client_id__in=SITES).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0054_signin_sites")]

    operations = [migrations.RunPython(add_clients, remove_clients)]
