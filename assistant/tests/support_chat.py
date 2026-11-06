# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fixtures for the chat interface tests (package 5.4).

The tests never contact a provider and never depend on the implementation of
``assistant.runner``: ``RunnerDouble`` replaces the runner functions that the
views call (``assistant.views.chat.runner.<name>``) and writes the same rows
that the runner contract describes.
"""
from contextlib import ExitStack
from unittest.mock import patch


from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone

from assistant import gate, runner
from assistant.models import AssistantSettings, Conversation, GenerationRun, Message

ENDPOINT = 'http://127.0.0.1:11434/v1'
READY_SETTINGS = override_settings(
    ASSISTANT_ENABLED=True, ASSISTANT_PROVIDERS=('openai', 'anthropic', 'compatible'),
    ASSISTANT_COMPATIBLE_ENDPOINTS=(ENDPOINT,),
)


def refused(code):
    """Return a ``runner.ReplyRefused`` with ``code``, whatever its constructor."""
    try:
        error = runner.ReplyRefused(code)
    except TypeError:
        error = runner.ReplyRefused()
    if getattr(error, 'code', None) != code:
        error.code = code
    return error


def make_user(name):
    return get_user_model().objects.create_user(username=name, password='synthetic-chat-password')


def ready(user):
    """Store a complete configuration: compatible endpoint, model, notice."""
    return AssistantSettings.objects.create(
        user=user, enabled=True, provider='compatible', base_url=ENDPOINT, model='fake-model',
        privacy_notice_version=gate.PRIVACY_NOTICE_VERSION, privacy_acknowledged_at=timezone.now())


def conversation_with_reply(user, *, question='How much can I spend?', reply='**Left**: 100.00',
                            status=GenerationRun.Status.COMPLETED, error_code='', stop_reason='completed',
                            tokens=(120, 30), title='Spending'):
    """Create one version 2 conversation with a question and its run."""
    conversation = Conversation.objects.create(user=user, title=title)
    asked = Message.objects.create(conversation=conversation, role='user', content=question)
    answer = (Message.objects.create(conversation=conversation, role='assistant', content=reply)
              if reply else None)
    run = GenerationRun.objects.create(
        conversation=conversation, model_slug='fake-model', input_message=asked, output_message=answer,
        session_digest='', provider='compatible', instructions_version=7, status=status,
        error_code=error_code, stop_reason=stop_reason, input_tokens=tokens[0], output_tokens=tokens[1])
    return conversation, run


def legacy_conversation(user):
    """Create a conversation of version 1: messages and a run without v2 fields."""
    conversation = Conversation.objects.create(user=user, title='Legacy chat')
    asked = Message.objects.create(conversation=conversation, role='user', content='Old question')
    answer = Message.objects.create(conversation=conversation, role='assistant', content='Old answer')
    GenerationRun.objects.create(conversation=conversation, model_slug='gpt-old', input_message=asked,
                                 output_message=answer, session_digest='legacy',
                                 status=GenerationRun.Status.COMPLETED)
    return conversation


class RunnerDouble:
    """Replace the runner functions that the chat views call.

    ``events`` are the ReplyEvent keyword sets that ``stream_reply`` yields.
    A ``done`` event stores the reply text joined from the ``text`` events.
    """

    def __init__(self, events=None, *, refuse=None, consulted=(), active=None, cancelled=True):
        self.events = events if events is not None else (
            {'kind': 'text', 'text': 'Left to spend: '}, {'kind': 'text', 'text': '**100.00**'},
            {'kind': 'usage', 'input_tokens': 40, 'output_tokens': 9},
            {'kind': 'done', 'stop_reason': 'completed', 'input_tokens': 40, 'output_tokens': 9})
        self.refuse = refuse
        self.consulted = tuple(consulted)
        self.active = active
        self.cancelled = cancelled
        self.calls = []
        self.stack = None

    def __enter__(self):
        self.stack = ExitStack()
        target = 'assistant.views.chat.runner.'
        for name in ('start_reply', 'stream_reply', 'run_reply', 'cancel_reply', 'active_run_id',
                     'consulted_tools'):
            self.stack.enter_context(patch(target + name, side_effect=getattr(self, name)))
        return self

    def __exit__(self, *exc):
        self.stack.close()

    def names(self):
        return [call[0] for call in self.calls]

    def start_reply(self, user, conversation, text):
        self.calls.append(('start_reply', text))
        if self.refuse:
            raise refused(self.refuse)
        message = Message.objects.create(conversation=conversation, role='user', content=text)
        run = GenerationRun.objects.create(
            conversation=conversation, model_slug='fake-model', input_message=message, session_digest='',
            provider='compatible', instructions_version=7)
        return runner.Reply(run_id=run.pk, conversation_id=conversation.pk, message_id=message.pk)

    def stream_reply(self, reply):
        self.calls.append(('stream_reply', reply.run_id))
        run = GenerationRun.objects.get(pk=reply.run_id)
        text = []
        for values in self.events:
            values = dict(values)
            if values['kind'] == 'text':
                text.append(values['text'])
            if values['kind'] == 'done':
                answer = Message.objects.create(conversation=run.conversation, role='assistant',
                                                content=''.join(text))
                run.output_message = answer
                run.status = GenerationRun.Status.COMPLETED
                run.stop_reason = values.get('stop_reason', 'completed')
                run.save()
                values['message_id'] = answer.pk
            if values['kind'] == 'error':
                run.status = GenerationRun.Status.FAILED
                run.error_code = values.get('code', '')
                run.save()
            yield runner.ReplyEvent(**values)

    def run_reply(self, reply):
        self.calls.append(('run_reply', reply.run_id))
        last = None
        for event in self.stream_reply(reply):
            last = event
        return last

    def cancel_reply(self, user, run_id):
        self.calls.append(('cancel_reply', run_id))
        return self.cancelled

    def active_run_id(self, user):
        return self.active

    def consulted_tools(self, run_id):
        return self.consulted


