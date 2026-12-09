from django.contrib import admin
from django.urls import include, path
from .views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/health/", health, name="health"),
    path("api/users/", include("users.urls")),
    path("api/ai/", include("ai_api.urls")),
    path("api/conversations/", include("conversation_history.urls")),
    path("api/telegram/", include("telegram_api.urls")),
    path("api/google/", include("google_api.urls")),
]
