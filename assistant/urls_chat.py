# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Chat routes of the assistant (docs/v2/assistant.md, "Interface").

``assistant.urls`` adds these patterns to the ``assistant`` namespace, so this
module has no ``app_name``. A GET never contacts a provider and never writes;
every state change is a POST.
"""
from django.urls import path

from assistant.views import chat

urlpatterns = [
    path('', chat.conversations, name='conversations'),
    path('new/', chat.new, name='new'),
    path('c/<uuid:pk>/', chat.conversation, name='conversation'),
    path('c/<uuid:pk>/send/', chat.send, name='send'),
    path('c/<uuid:pk>/stop/', chat.stop, name='stop'),
    path('c/<uuid:pk>/rename/', chat.rename, name='rename'),
    path('c/<uuid:pk>/delete/', chat.delete, name='delete'),
    path('c/<uuid:pk>/export/', chat.export_markdown, name='export'),
]
