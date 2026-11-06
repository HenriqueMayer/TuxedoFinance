# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Assistant routes (docs/v2/assistant.md).

``core.urls`` includes this module only while the installation gate is on, so
every route of the app is absent when the operator turns the assistant off.

The settings page answers GET and POST on one route. Each POST carries the
``action`` field of ``assistant.forms.ActionForm`` (save, remove_key, test,
load_models, delete_all), so the page keeps one URL for its five actions.
"""
from importlib import util

from django.urls import path

from assistant.settings_views import settings_page

app_name = 'assistant'

urlpatterns = [
    path('settings/', settings_page, name='settings'),
]

# Hook for package 5.4 (chat interface). That package adds
# ``assistant/urls_chat.py`` with its own ``urlpatterns`` and the routes join
# this namespace. The spec check keeps this module importable before that file
# exists, and an import error inside it is not hidden.
if util.find_spec('assistant.urls_chat') is not None:
    from assistant import urls_chat

    urlpatterns += urls_chat.urlpatterns
