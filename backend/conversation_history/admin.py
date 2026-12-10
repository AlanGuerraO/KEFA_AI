from django.contrib import admin

from .models import Conversation, ConversationMessage, ToolExecution


admin.site.register(Conversation)
admin.site.register(ConversationMessage)
admin.site.register(ToolExecution)
