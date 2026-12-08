from django.urls import path

from .views import (
    telegram_webhook,
    generate_link_token,
    telegram_status,
    unlink_telegram,
)

urlpatterns = [
    path("webhook/", telegram_webhook, name="telegram_webhook"),
    path("link-token/", generate_link_token, name="telegram_link_token"),
    path("status/", telegram_status, name="telegram_status"),
    path("unlink/", unlink_telegram, name="telegram_unlink"),
]
