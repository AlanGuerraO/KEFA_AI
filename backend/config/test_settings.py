"""Isolated, disposable settings for Django's local automated tests."""
import os

os.environ.setdefault("SECRET_KEY", "local-test-only-not-for-deployment")

from .settings import *  # noqa: F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}
