# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Markdown export of one conversation (docs/v2/assistant.md, "Interface").

The export holds the stored messages, never rendered HTML. A Markdown viewer
that opens the file must load nothing and offer no live link, because a reply
can carry text from untrusted records (finding S-3). Message text therefore
goes through ``assistant.markdown.inert_markdown``: control and bidirectional
characters are removed, links and images become the text ``label (url)`` as on
the page, raw HTML is escaped and autolinks are neutralized. Emphasis, lists,
tables and code keep their Markdown form. Metadata that this module writes,
for example the title and tool names, is escaped as Markdown text.

Each reply of version 2 carries its "Consulted" line, its tokens and its stop
reason or error note, in the language of the request.
"""
from django.db.models import Q
from django.utils.translation import gettext as _

from assistant import markdown, runner
from assistant.models import GenerationRun
from assistant.views.notes import STOP_NOTES, consulted_summary, error_note

BATCH = 100


def _inline(value):
    """Return ``value`` as one line of escaped Markdown text."""
    value = ' '.join(markdown.clean_text(value).split())
    for character in '\\`*_{}[]<>#|@':
        value = value.replace(character, '\\' + character)
    # A title can hold a URL; as text it must not become an autolink.
    return value.replace('://', ':\\/\\/').replace('www.', 'www\\.').replace('WWW.', 'WWW\\.')


def _run_lines(run):
    lines = []
    if run.instructions_version > 0 or run.provider:
        consulted = consulted_summary(runner.consulted_tools(run.pk))
        if consulted:
            lines.append(_('Consulted: %(tools)s') % {'tools': _inline(', '.join(consulted))})
    if run.input_tokens or run.output_tokens:
        lines.append(_('Tokens: %(input)s in, %(output)s out') % {
            'input': run.input_tokens, 'output': run.output_tokens})
    if run.status == GenerationRun.Status.CANCELLED:
        lines.append(str(error_note('cancelled')))
    elif run.status == GenerationRun.Status.FAILED:
        lines.append(str(error_note(run.error_code)))
    elif run.status == GenerationRun.Status.RUNNING:
        lines.append(_('This reply was still in progress at the time of the export.'))
    elif run.stop_reason in STOP_NOTES:
        lines.append(str(STOP_NOTES[run.stop_reason]))
    return lines


def _messages(conversation):
    """Yield every message in order, in batches, with its run."""
    cursor = None
    while True:
        query = conversation.messages.order_by('created_at', 'pk')
        if cursor is not None:
            query = query.filter(Q(created_at__gt=cursor[0]) | Q(created_at=cursor[0], pk__gt=cursor[1]))
        batch = list(query[:BATCH])
        if not batch:
            return
        identifiers = [message.pk for message in batch]
        runs = GenerationRun.objects.filter(conversation=conversation).filter(
            Q(input_message_id__in=identifiers) | Q(output_message_id__in=identifiers))
        by_input, by_output = {}, {}
        for run in runs:
            by_input[run.input_message_id] = run
            if run.output_message_id:
                by_output[run.output_message_id] = run
        for message in batch:
            if message.role == 'assistant':
                yield message, by_output.get(message.pk), False
            else:
                run = by_input.get(message.pk)
                yield message, run, run is not None and not run.output_message_id
        cursor = batch[-1].created_at, batch[-1].pk


def conversation_markdown(conversation):
    """Return the complete conversation as Markdown text."""
    parts = ['# ' + _inline(conversation.title or _('Untitled conversation')) + '\n\n']
    for message, run, without_reply in _messages(conversation):
        role = _('You') if message.role == 'user' else _('Tuxedo')
        parts.append('## ' + role + '\n\n')
        parts.append(markdown.inert_markdown(message.content).strip() + '\n')
        if run is not None and (message.role == 'assistant' or without_reply):
            lines = _run_lines(run)
            if lines:
                parts.append('\n' + '\n>\n'.join('> ' + line for line in lines) + '\n')
        parts.append('\n---\n\n')
    return ''.join(parts)
