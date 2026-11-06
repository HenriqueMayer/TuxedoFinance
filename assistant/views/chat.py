# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Conversation list, conversation page and chat actions (docs/v2/assistant.md).

Routes and the reply runner API are fixed by the phase 5 contract:
``assistant.runner`` starts, streams, runs and cancels a reply. These views
never contact a provider themselves.

Rules:

* A GET never contacts a provider and never writes. Every state change is a
  POST with CSRF protection.
* Every view reads the conversation through its owner. The conversation of
  another user is a 404.
* ``send`` (and ``new`` with a question) streams ``text/event-stream`` when the
  request accepts it, so the page can show the reply while it arrives. Without
  that header the view waits for the complete reply and answers 303 to the
  conversation, which is the path without JavaScript.
* A refused start (``runner.ReplyRefused``) sends nothing. The page shows the
  translated reason as a form error and keeps the typed question.
* A conversation of version 1 has messages but no run of version 2. It stays
  readable and exportable, and it gets no composer.
"""
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.vary import vary_on_headers

from assistant import credentials, export, gate, markdown, runner
from assistant.models import AssistantSettings, Conversation, GenerationRun, Message
from assistant.views.forms import ComposerForm, RenameForm, title_from_question
from assistant.views.notes import (
    BLOCKING_MESSAGES, STOP_NOTES, TOOL_STATUS_LABELS, consulted_summary, error_note,
    refusal_message, tool_label,
)

logger = logging.getLogger('assistant.chat')

PAGE_SIZE = 20
# The page shows the latest messages of a long conversation. The export always
# holds the complete history.
MESSAGE_LIMIT = 200

# A run of version 2 records its provider and its instructions version. Rows of
# version 1 keep the default values of these fields.
V2_RUN = Q(instructions_version__gt=0) | ~Q(provider='')

def _require_gate():
    gate.require_installation_gate()


def _owned(request, pk):
    """Return the conversation ``pk`` of the signed-in user, or raise 404."""
    _require_gate()
    return get_object_or_404(Conversation, pk=pk, user=request.user)


def _blocking_reason(user):
    row = AssistantSettings.for_user(user)
    return row.blocking_reason(credential=credentials.credential_for(user, row.provider))


def _is_legacy(conversation):
    return (conversation.messages.exists()
            and not conversation.generation_runs.filter(V2_RUN).exists())


def _wants_stream(request):
    return 'text/event-stream' in request.headers.get('Accept', '')


def _wants_json(request):
    return 'application/json' in request.headers.get('Accept', '')


def _see_other(url):
    response = HttpResponseRedirect(url)
    response.status_code = 303
    return response


def _private(response):
    # Only the cache rule. A page-level "Referrer-Policy: no-referrer" would
    # make the browser send "Origin: null" with the forms of the page, which
    # the CSRF origin check refuses.
    response['Cache-Control'] = 'private, no-store, no-cache, max-age=0'
    return response


# Rendering ------------------------------------------------------------------


def _run_details(run):
    """Return the visible facts of one run: summary, tokens and note."""
    if run is None:
        return {'consulted': [], 'tokens': None, 'note': '', 'note_kind': ''}
    is_v2 = run.instructions_version > 0 or bool(run.provider)
    consulted = consulted_summary(runner.consulted_tools(run.pk)) if is_v2 else []
    tokens = ({'input': run.input_tokens, 'output': run.output_tokens}
              if run.input_tokens or run.output_tokens else None)
    note, kind = '', ''
    if run.status == GenerationRun.Status.CANCELLED:
        note, kind = error_note('cancelled'), 'stopped'
    elif run.status == GenerationRun.Status.FAILED:
        note, kind = error_note(run.error_code), 'error'
    elif run.status == GenerationRun.Status.RUNNING:
        note, kind = _('Tuxedo is answering this question. Reload the page to see the reply.'), 'running'
    elif run.stop_reason in STOP_NOTES:
        note, kind = STOP_NOTES[run.stop_reason], 'stopped'
    return {'consulted': consulted, 'tokens': tokens, 'note': note, 'note_kind': kind}


def _thread(conversation):
    """Return the latest messages of ``conversation`` as display items."""
    rows = list(conversation.messages.order_by('-created_at', '-pk')[:MESSAGE_LIMIT + 1])
    truncated = len(rows) > MESSAGE_LIMIT
    rows = rows[:MESSAGE_LIMIT]
    rows.reverse()
    identifiers = [row.pk for row in rows]
    runs = GenerationRun.objects.filter(conversation=conversation).filter(
        Q(input_message_id__in=identifiers) | Q(output_message_id__in=identifiers))
    by_input, by_output = {}, {}
    for run in runs:
        by_input[run.input_message_id] = run
        if run.output_message_id:
            by_output[run.output_message_id] = run
    items = []
    for message in rows:
        if message.role == Message.Role.ASSISTANT:
            items.append({'kind': 'reply', 'id': message.pk, 'html': markdown.render(message.content),
                          **_run_details(by_output.get(message.pk))})
            continue
        items.append({'kind': 'question', 'id': message.pk,
                      'text': markdown.clean_text(message.content)})
        run = by_input.get(message.pk)
        if run is not None and not run.output_message_id:
            # A run without a stored reply: still running, stopped before the
            # first word, or failed. Its note stands in for the reply.
            details = _run_details(run)
            if details['note'] or details['consulted']:
                items.append({'kind': 'note', 'id': run.pk, **details})
    return items, truncated


def _composer_context(user, *, legacy=False):
    reason = _blocking_reason(user)
    return {'blocking_reason': reason, 'blocking_message': BLOCKING_MESSAGES.get(reason, ''),
            'legacy': legacy}


def _list_context(request):
    v2_runs = GenerationRun.objects.filter(conversation=OuterRef('pk')).filter(V2_RUN)
    any_message = Message.objects.filter(conversation=OuterRef('pk'))
    rows = (Conversation.objects.filter(user=request.user)
            .annotate(has_v2=Exists(v2_runs), has_messages=Exists(any_message))
            .order_by('-updated_at', '-pk'))
    page = Paginator(rows, PAGE_SIZE).get_page(request.GET.get('page'))
    return {'page_obj': page, 'conversations': page.object_list}


def _render_list(request, *, form=None, status=200):
    context = {**_list_context(request), **_composer_context(request.user),
               'form': form or ComposerForm(), 'composer_action': reverse('assistant:new')}
    return _private(render(request, 'assistant/conversations.html', context, status=status))


def _render_conversation(request, conversation, *, form=None, rename_form=None, status=200):
    legacy = _is_legacy(conversation)
    items, truncated = _thread(conversation)
    active = runner.active_run_id(request.user)
    active_here = bool(active) and GenerationRun.objects.filter(
        pk=active, conversation=conversation).exists()
    context = {
        **_composer_context(request.user, legacy=legacy),
        'conversation': conversation,
        'items': items,
        'truncated': truncated,
        'active_here': active_here,
        'form': form or ComposerForm(),
        'rename_form': rename_form or RenameForm(initial={'title': conversation.title}),
        'composer_action': reverse('assistant:send', args=[conversation.pk]),
    }
    return _private(render(request, 'assistant/conversation.html', context, status=status))


# Streaming ------------------------------------------------------------------


def _event_data(event):
    """Return the JSON fields of one ReplyEvent for the page."""
    if event.kind == 'text':
        return {'text': event.text}
    if event.kind == 'tool':
        return {'tool': event.tool, 'label': str(tool_label(event.tool)), 'status': event.status,
                'status_label': str(TOOL_STATUS_LABELS.get(event.status, ''))}
    if event.kind == 'usage':
        return {'input_tokens': event.input_tokens, 'output_tokens': event.output_tokens}
    if event.kind == 'done':
        return {'message': str(event.message_id) if event.message_id else '',
                'stop_reason': event.stop_reason, 'input_tokens': event.input_tokens,
                'output_tokens': event.output_tokens,
                'note': str(STOP_NOTES.get(event.stop_reason, ''))}
    if event.kind == 'error':
        return {'code': event.code, 'note': str(error_note(event.code))}
    return {}


def _sse(kind, data):
    payload = json.dumps(data, ensure_ascii=True, separators=(',', ':'))
    return f'event: {kind}\ndata: {payload}\n\n'.encode('utf-8')


def _stream(conversation, reply):
    """Return the streamed reply as Server-Sent Events.

    The first event, ``start``, gives the conversation URL. The page reads the
    stored reply from that URL after the terminal event.
    """
    url = reverse('assistant:conversation', args=[conversation.pk])
    language = translation.get_language()

    def events():
        stream = runner.stream_reply(reply)
        try:
            with translation.override(language):
                yield _sse('start', {'conversation': url, 'run': str(reply.run_id)})
                for event in stream:
                    yield _sse(event.kind, _event_data(event))
        finally:
            # A closed connection closes this generator. The runner then
            # stores the partial reply and ends the run.
            close = getattr(stream, 'close', None)
            if callable(close):
                close()

    response = StreamingHttpResponse(events(), content_type='text/event-stream; charset=utf-8')
    response['X-Accel-Buffering'] = 'no'
    return _private(response)


def _respond(request, conversation, reply):
    if _wants_stream(request):
        return _stream(conversation, reply)
    # No JavaScript: wait for the complete reply, then show the conversation.
    runner.run_reply(reply)
    return _see_other(reverse('assistant:conversation', args=[conversation.pk]) + '#assistant-latest')


# Views ----------------------------------------------------------------------


@never_cache
@login_required
@require_GET
def conversations(request):
    """List the conversations of the signed-in user, newest first."""
    _require_gate()
    return _render_list(request)


@never_cache
@login_required
@require_GET
def conversation(request, pk):
    """Show one conversation with its latest messages."""
    return _render_conversation(request, _owned(request, pk))


@never_cache
@login_required
@require_POST
@vary_on_headers('Accept')
def new(request):
    """Create a conversation. With a question, start its first reply."""
    _require_gate()
    if 'text' not in request.POST:
        created = Conversation.objects.create(user=request.user)
        return _see_other(reverse('assistant:conversation', args=[created.pk]))
    form = ComposerForm(request.POST)
    if not form.is_valid():
        return _render_list(request, form=form, status=400)
    text = form.cleaned_data['text']
    try:
        # The conversation exists only when the reply starts: a refused start
        # leaves no empty conversation behind.
        with transaction.atomic():
            created = Conversation.objects.create(user=request.user, title=title_from_question(text))
            reply = runner.start_reply(request.user, created, text)
    except runner.ReplyRefused as refused:
        logger.info('assistant.chat.refused code=%s', refused.code)
        form.add_error(None, refusal_message(refused.code))
        return _render_list(request, form=form, status=409)
    return _respond(request, created, reply)


@never_cache
@login_required
@require_POST
@vary_on_headers('Accept')
def send(request, pk):
    """Start a reply to one question in an existing conversation."""
    owned = _owned(request, pk)
    form = ComposerForm(request.POST)
    if _is_legacy(owned):
        form.is_valid()
        form.add_error(None, _('This conversation comes from an earlier version and is read-only. '
                               'Nothing was sent.'))
        return _render_conversation(request, owned, form=form, status=409)
    if not form.is_valid():
        return _render_conversation(request, owned, form=form, status=400)
    try:
        reply = runner.start_reply(request.user, owned, form.cleaned_data['text'])
    except runner.ReplyRefused as refused:
        logger.info('assistant.chat.refused code=%s', refused.code)
        form.add_error(None, refusal_message(refused.code))
        return _render_conversation(request, owned, form=form, status=409)
    if not owned.title:
        Conversation.objects.filter(pk=owned.pk, title='').update(
            title=title_from_question(form.cleaned_data['text']))
    return _respond(request, owned, reply)


@never_cache
@login_required
@require_POST
def stop(request, pk):
    """Cancel the active reply of this user when it belongs to this conversation."""
    owned = _owned(request, pk)
    run_id = runner.active_run_id(request.user)
    stopped = False
    if run_id and GenerationRun.objects.filter(pk=run_id, conversation=owned).exists():
        stopped = runner.cancel_reply(request.user, run_id)
    if _wants_json(request):
        return _private(JsonResponse({'stopped': bool(stopped)}))
    if stopped:
        messages.info(request, _('The reply was stopped.'))
    return _see_other(reverse('assistant:conversation', args=[owned.pk]) + '#assistant-latest')


@never_cache
@login_required
@require_POST
def rename(request, pk):
    owned = _owned(request, pk)
    form = RenameForm(request.POST)
    if not form.is_valid():
        return _render_conversation(request, owned, rename_form=form, status=400)
    # A rename does not move the conversation in the list, which is ordered by
    # its last change of content.
    Conversation.objects.filter(pk=owned.pk).update(title=form.cleaned_data['title'])
    messages.success(request, _('The conversation was renamed.'))
    return _see_other(reverse('assistant:conversation', args=[owned.pk]))


@never_cache
@login_required
@require_POST
def delete(request, pk):
    """Delete one conversation with its messages, runs and tool records."""
    owned = _owned(request, pk)
    run_id = runner.active_run_id(request.user)
    if run_id and GenerationRun.objects.filter(pk=run_id, conversation=owned).exists():
        runner.cancel_reply(request.user, run_id)
    owned.delete()
    messages.success(request, _('The conversation was deleted.'))
    return _see_other(reverse('assistant:conversations'))


@never_cache
@login_required
@require_POST
def export_markdown(request, pk):
    """Download the complete conversation as a Markdown file."""
    owned = _owned(request, pk)
    response = HttpResponse(export.conversation_markdown(owned),
                            content_type='text/markdown; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="tuxedo-conversation-{owned.pk}.md"'
    response['X-Content-Type-Options'] = 'nosniff'
    return _private(response)
