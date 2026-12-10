from django.urls import path

from .views import conversation_list, conversation_messages


urlpatterns = [
    path("", conversation_list, name="conversation-list"),
    path("<int:conversation_id>/messages/", conversation_messages, name="conversation-messages"),
]
