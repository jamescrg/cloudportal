"""The sibling sites that sign in with a CloudPortal account
(accounts/signin.py), each an OAuth client of the site: public (PKCE stands
for a secret), signing in by authorization code, sent back to its own
address and nowhere else, and with no consent page, being the site's own.
Made here so they are there on every deploy. The first is the packing
lists."""

from django.db import migrations

SITES = {"pack": ("Pack", "https://pack.cloud-portal.net/oauth")}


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
    dependencies = [
        ("accounts", "0053_test_role"),
        ("oauth2_provider", "0022_refreshtoken_token_family_index"),
    ]

    operations = [migrations.RunPython(add_clients, remove_clients)]
