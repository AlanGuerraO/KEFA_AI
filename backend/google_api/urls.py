from django.urls import path

from google_api.views import (
    google_callback,
    google_connect,
    google_status,
    google_unlink,
    internal_google_access_token,
)


urlpatterns = [
    path("connect/", google_connect, name="google-connect"),
    path("callback/", google_callback, name="google-callback"),
    path("status/", google_status, name="google-status"),
    path("unlink/", google_unlink, name="google-unlink"),
    path("internal/access-token/", internal_google_access_token, name="google-internal-access-token"),
]
