# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Adapter for the Anthropic Messages API.

Verified against the current official documentation on 2026-11-05:

* ``POST /v1/messages`` with ``stream: true`` answers server-sent events in this
  order: ``message_start`` (a Message with empty content and
  ``usage.input_tokens``), then for each content block a ``content_block_start``,
  one or more ``content_block_delta`` events and a ``content_block_stop``, then
  ``message_delta`` (``delta.stop_reason`` and a cumulative
  ``usage.output_tokens``) and finally ``message_stop``. ``ping`` events can
  appear anywhere, an ``error`` event can replace the rest of the stream, and
  there is no ``[DONE]`` sentinel.
* Delta types: ``text_delta``, ``input_json_delta`` (``partial_json``),
  ``thinking_delta`` and ``signature_delta``.
* A tool is ``{"name", "description", "input_schema"}``. The model answers a
  ``tool_use`` block with ``id``, ``name`` and ``input``. A result returns in a
  user message as ``{"type": "tool_result", "tool_use_id", "content"}``.
* A thinking block (``{"type": "thinking", "thinking", "signature"}``) and a
  ``redacted_thinking`` block (``{"type": "redacted_thinking", "data"}``) must
  return unchanged, in their original order. This adapter rebuilds the complete
  assistant content from the stream and keeps it as the opaque continuation.
* ``GET /v1/models`` answers ``data``, ``first_id``, ``last_id`` and
  ``has_more``. Each model carries ``id``, ``display_name``, ``lifecycle`` and
  ``capabilities.effort``, which states each supported effort level.
* Headers: ``x-api-key``, ``anthropic-version`` and ``content-type``.
* On API version ``2026-10-21`` a request that sends ``temperature``, ``top_p``
  or ``top_k`` is refused with 400 on every model. Reasoning depth uses
  ``output_config.effort`` with ``low``, ``medium``, ``high``, ``xhigh`` or
  ``max``. The adapter therefore reports no temperature support and refuses the
  two effort names that this provider does not have.
"""
import time

from django.views.decorators.debug import sensitive_variables

from assistant.providers.base import (
    MAX_CONTINUATION_BYTES, MAX_TOOL_BYTES, AdapterError, Capabilities, Continuation, FinalEvent, ModelInfo, TextDelta,
    ToolBatch, ToolCall, UsageEvent, outside_transaction, valid_call_id, valid_model,
)
from assistant.providers import transport as http
from assistant.secret import wrap

PROVIDER = 'anthropic'
BASE_URL = 'https://api.anthropic.com'
MESSAGES_ENDPOINT = BASE_URL + '/v1/messages'
MODELS_ENDPOINT = BASE_URL + '/v1/models?limit=1000'
# A pinned API version keeps the request and the stream shape stable.
API_VERSION = '2026-10-21'
EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
MAX_CONTENT_BLOCKS = 32
MAX_TOOL_CALLS = 10
# Blocks that this adapter understands. Another block is kept for the
# continuation but produces no visible text and no tool call.
BLOCK_TYPES = frozenset({'text', 'thinking', 'redacted_thinking', 'tool_use'})

ERROR_TYPE_MAP = {
    'invalid_request_error': 'request_rejected',
    'authentication_error': 'unauthorized',
    'permission_error': 'permission_denied',
    'not_found_error': 'invalid_model',
    'request_too_large': 'limit_exceeded',
    'rate_limit_error': 'rate_limited',
    'api_error': 'provider_error',
    'overloaded_error': 'unavailable',
    'timeout_error': 'timeout',
    'billing_error': 'permission_denied',
}
STOP_REASON_MAP = {'end_turn': 'completed', 'stop_sequence': 'completed',
                   'max_tokens': 'max_tokens', 'refusal': 'refusal'}


def error_code(body, default='provider_error'):
    """Return the normalized code of an error body. Provider text is discarded."""
    detail = body.get('error') if isinstance(body, dict) else None
    kind = detail.get('type') if isinstance(detail, dict) else None
    return ERROR_TYPE_MAP.get(kind, default)


def check_response(response):
    """Refuse an answer that is not a bounded 200.

    A rejected request takes its code from the machine type of the body, which
    is more exact than the status, for example a model that does not exist.
    """
    if not isinstance(response, http.TransportResponse):
        http.fail('invalid_response', stage='status', detail='shape')
    if response.status == 200:
        return response
    code = http.status_code(response.status)
    if response.status in {400, 404, 413, 422}:
        code = error_code(response.body, default=code)
    http.fail(code, status=response.status, stage='status', detail='http')


@sensitive_variables('api_key')
def check_key(api_key):
    if (not isinstance(api_key, str) or not api_key or len(api_key) > 16384
            or any(ord(char) < 33 or ord(char) > 126 for char in api_key)):
        http.fail('unauthorized', stage='credential', detail='shape')


class AnthropicAdapter:
    """One turn of the Anthropic Messages API, as typed events."""

    provider = PROVIDER

    def __init__(self, *, api_key='', base_url='', transport=None):
        # The key stays wrapped until _headers (assistant.secret).
        self.api_key = wrap(api_key)
        self.transport = transport or http.HTTPTransport()
        if base_url:
            http.fail('endpoint_not_allowed', stage='endpoint', detail='fixed')

    def __repr__(self):
        return 'AnthropicAdapter()'

    def capabilities(self):
        return Capabilities(tools=True, streaming=True, continuation=True, temperature=False,
                            reasoning_efforts=EFFORTS)

    @sensitive_variables('key', 'headers')
    def _headers(self, *, stream=False, json_body=False):
        key = self.api_key.reveal()
        check_key(key)
        headers = {'x-api-key': key, 'anthropic-version': API_VERSION,
                   'Accept': 'text/event-stream' if stream else 'application/json'}
        if json_body:
            headers['Content-Type'] = 'application/json'
        return headers

    def list_models(self):
        outside_transaction()
        response = check_response(self.transport('GET', MODELS_ENDPOINT,
                                                 headers=self._headers()))
        http.check_content_type(response, 'application/json')
        rows = response.body.get('data') if isinstance(response.body, dict) else None
        if not isinstance(rows, list) or len(rows) > 1000:
            http.fail('invalid_response', stage='models', detail='shape')
        models, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                http.fail('invalid_response', stage='models', detail='row')
            slug = row.get('id')
            if not valid_model(slug) or slug in seen or row.get('lifecycle') == 'retired':
                continue
            seen.add(slug)
            label = row.get('display_name')
            models.append(ModelInfo(
                slug=slug,
                label=label if isinstance(label, str) and len(label) <= 400 else slug,
                reasoning_efforts=_efforts(row.get('capabilities'))))
        return tuple(models)

    def turn(self, request, cancellation):
        outside_transaction()
        if not valid_model(request.model):
            http.fail('invalid_model', stage='request', detail='model')
        if request.temperature is not None:
            # The pinned API version refuses temperature on every model.
            http.fail('request_rejected', stage='request', detail='temperature')
        if request.reasoning_effort and request.reasoning_effort not in EFFORTS:
            http.fail('invalid_reasoning_effort', stage='request', detail='effort')
        body = self._body(request)
        response = self.transport('POST', MESSAGES_ENDPOINT, headers=self._headers(
            stream=True, json_body=True), data=body, stream=True, cancellation=cancellation)
        try:
            check_response(response)
            http.check_content_type(response, 'text/event-stream')
        except AdapterError:
            _close(response.stream)
            raise
        source = response.stream
        if source is None or not callable(getattr(source, 'readline', None)):
            http.fail('invalid_response', stage='stream', detail='body')
        try:
            yield from _Reader(request).run(source, cancellation)
        finally:
            _close(source)

    def _body(self, request):
        body = {
            'model': request.model,
            'max_tokens': request.max_output_tokens,
            'system': request.instructions,
            'messages': self._messages(request),
            'stream': True,
        }
        if request.reasoning_effort:
            body['output_config'] = {'effort': request.reasoning_effort}
        if request.tools:
            body['tools'] = [_tool_schema(tool) for tool in request.tools]
        return body

    @staticmethod
    def _messages(request):
        messages = [{'role': turn.role, 'content': [{'type': 'text', 'text': turn.content}]}
                    for turn in request.history]
        if request.continuation is None:
            return messages
        if request.continuation.provider != PROVIDER:
            http.fail('request_rejected', stage='continuation', detail='provider')
        blocks = http.load_json(request.continuation.payload, stage='continuation')
        if (not isinstance(blocks, list) or not blocks or len(blocks) > MAX_CONTENT_BLOCKS
                or not all(isinstance(block, dict) for block in blocks)):
            http.fail('request_rejected', stage='continuation', detail='shape')
        # The assistant turn repeats its thinking and tool_use blocks unchanged;
        # the results follow in one user message.
        results = [{'type': 'tool_result', 'tool_use_id': result.call_id,
                    'content': result.content} for result in request.tool_results]
        messages.append({'role': 'assistant', 'content': blocks})
        if results:
            messages.append({'role': 'user', 'content': results})
        return messages


def _efforts(capabilities):
    """Return the effort levels that one model advertises."""
    effort = capabilities.get('effort') if isinstance(capabilities, dict) else None
    if not isinstance(effort, dict) or effort.get('supported') is not True:
        return ()
    found = []
    for level in EFFORTS:
        support = effort.get(level)
        if isinstance(support, dict) and support.get('supported') is True:
            found.append(level)
    return tuple(found)


def _tool_schema(tool):
    schema = {'name': tool['name'], 'input_schema': tool['parameters']}
    if tool.get('description'):
        schema['description'] = tool['description']
    return schema


def _close(source):
    if callable(getattr(source, 'close', None)):
        try:
            source.close()
        except Exception:
            pass


class _Reader:
    """Rebuild the assistant content blocks of one Messages stream."""

    def __init__(self, request):
        self.allowed = {tool['name'] for tool in request.tools}
        self.open_blocks = {}
        self.blocks = {}
        self.stop_reason = ''
        self.input_tokens = 0
        self.output_tokens = 0

    def run(self, source, cancellation):
        deadline = getattr(source, 'deadline', None)
        if not isinstance(deadline, (int, float)):
            deadline = time.monotonic() + http.TOTAL_TIMEOUT
        for payload in http.iter_events(source, cancellation, deadline):
            event = http.load_json(payload, stage='stream')
            if not isinstance(event, dict):
                http.fail('invalid_response', stage='stream', detail='event')
            kind = event.get('type')
            if kind == 'content_block_delta':
                text = self._delta(event)
                if text:
                    yield TextDelta(text)
            elif kind == 'content_block_start':
                self._start(event)
            elif kind == 'content_block_stop':
                self._stop(event)
            elif kind == 'message_start':
                self._message_start(event)
            elif kind == 'message_delta':
                self._message_delta(event)
            elif kind == 'message_stop':
                yield from self._finish()
                return
            elif kind == 'error':
                http.fail(error_code(event), stage='stream', detail='error')
            # ping and a type this version does not know are ignored, as the
            # official documentation asks.
        http.fail('interrupted', stage='stream', detail='eof')

    def _index(self, event):
        index = event.get('index')
        if type(index) is not int or not 0 <= index < MAX_CONTENT_BLOCKS:
            http.fail('invalid_response', stage='stream', detail='index')
        return index

    def _start(self, event):
        index = self._index(event)
        block = event.get('content_block')
        if not isinstance(block, dict) or index in self.open_blocks or index in self.blocks:
            http.fail('invalid_response', stage='stream', detail='start')
        kind = block.get('type')
        state = {'type': kind if isinstance(kind, str) else '', 'raw': block,
                 'text': [], 'thinking': [], 'signature': block.get('signature') or '',
                 'json': []}
        if state['type'] == 'tool_use' and not (
                valid_call_id(block.get('id')) and isinstance(block.get('name'), str)):
            http.fail('invalid_response', stage='stream', detail='tool_use')
        self.open_blocks[index] = state

    def _delta(self, event):
        index = self._index(event)
        state = self.open_blocks.get(index)
        delta = event.get('delta')
        if state is None or not isinstance(delta, dict):
            http.fail('invalid_response', stage='stream', detail='delta')
        kind = delta.get('type')
        if kind == 'text_delta':
            value = delta.get('text')
            if not isinstance(value, str):
                http.fail('invalid_response', stage='stream', detail='text')
            state['text'].append(value)
            return value if state['type'] == 'text' else ''
        if kind == 'thinking_delta':
            value = delta.get('thinking')
            if not isinstance(value, str):
                http.fail('invalid_response', stage='stream', detail='thinking')
            state['thinking'].append(value)
        elif kind == 'signature_delta':
            value = delta.get('signature')
            if not isinstance(value, str):
                http.fail('invalid_response', stage='stream', detail='signature')
            state['signature'] = value
        elif kind == 'input_json_delta':
            value = delta.get('partial_json')
            if not isinstance(value, str):
                http.fail('invalid_response', stage='stream', detail='partial_json')
            state['json'].append(value)
            if sum(len(part.encode('utf-8')) for part in state['json']) > MAX_TOOL_BYTES:
                http.fail('limit_exceeded', stage='tool', detail='size')
        return ''

    def _stop(self, event):
        index = self._index(event)
        state = self.open_blocks.pop(index, None)
        if state is None:
            http.fail('invalid_response', stage='stream', detail='stop')
        self.blocks[index] = self._block(state)
        http.dump_json(list(self.blocks.values()), MAX_CONTINUATION_BYTES, stage='continuation')

    @staticmethod
    def _block(state):
        """Return one complete content block, as the provider needs it again."""
        kind = state['type']
        if kind == 'text':
            return {'type': 'text', 'text': ''.join(state['text'])}
        if kind == 'thinking':
            # The signature belongs to the thinking block: a block without it
            # is refused when it returns.
            if not state['signature']:
                http.fail('invalid_response', stage='stream', detail='signature')
            return {'type': 'thinking', 'thinking': ''.join(state['thinking']),
                    'signature': state['signature']}
        if kind == 'redacted_thinking':
            data = state['raw'].get('data')
            if not isinstance(data, str) or not data:
                http.fail('invalid_response', stage='stream', detail='redacted')
            return {'type': 'redacted_thinking', 'data': data}
        if kind == 'tool_use':
            arguments = ''.join(state['json']) or '{}'
            parsed = http.load_json(arguments, stage='tool')
            if not isinstance(parsed, dict):
                http.fail('invalid_response', stage='tool', detail='arguments')
            return {'type': 'tool_use', 'id': state['raw']['id'],
                    'name': state['raw']['name'], 'input': parsed}
        if kind not in BLOCK_TYPES:
            # Keep an unknown block unchanged so the continuation stays valid.
            return state['raw']
        http.fail('invalid_response', stage='stream', detail='block')

    def _message_start(self, event):
        message = event.get('message')
        usage = message.get('usage') if isinstance(message, dict) else None
        if isinstance(usage, dict):
            self.input_tokens = _tokens(usage.get('input_tokens'))
            self.output_tokens = _tokens(usage.get('output_tokens'))

    def _message_delta(self, event):
        delta = event.get('delta')
        if isinstance(delta, dict) and isinstance(delta.get('stop_reason'), str):
            self.stop_reason = delta['stop_reason']
        usage = event.get('usage')
        if isinstance(usage, dict):
            # The usage of message_delta is cumulative, so it replaces the value.
            if usage.get('input_tokens') is not None:
                self.input_tokens = _tokens(usage.get('input_tokens'))
            if usage.get('output_tokens') is not None:
                self.output_tokens = _tokens(usage.get('output_tokens'))

    def _finish(self):
        if self.open_blocks:
            http.fail('invalid_response', stage='stream', detail='open_block')
        if set(self.blocks) != set(range(len(self.blocks))):
            http.fail('invalid_response', stage='stream', detail='gap')
        blocks = [self.blocks[index] for index in range(len(self.blocks))]
        calls = self._tool_calls(blocks)
        if self.input_tokens or self.output_tokens:
            yield UsageEvent(input_tokens=self.input_tokens, output_tokens=self.output_tokens)
        if calls:
            if self.stop_reason != 'tool_use':
                http.fail('invalid_response', stage='stream', detail='stop_reason')
            yield ToolBatch(calls=calls, continuation=Continuation(
                provider=PROVIDER,
                payload=http.dump_json(blocks, MAX_CONTINUATION_BYTES, stage='continuation')))
            yield FinalEvent('tool_calls')
            return
        if self.stop_reason == 'tool_use':
            http.fail('invalid_response', stage='stream', detail='stop_reason')
        if self.stop_reason and self.stop_reason not in STOP_REASON_MAP:
            # pause_turn belongs to server-side tools, which this product does
            # not use, so the turn has no usable result.
            http.fail('incomplete', stage='stream', detail='stop_reason')
        yield FinalEvent(STOP_REASON_MAP.get(self.stop_reason, 'completed'))

    def _tool_calls(self, blocks):
        calls, seen = [], set()
        for block in blocks:
            if block.get('type') != 'tool_use':
                continue
            name, call_id = block.get('name'), block.get('id')
            if name not in self.allowed:
                http.fail('invalid_response', stage='tool', detail='name')
            if call_id in seen:
                http.fail('invalid_response', stage='tool', detail='call_id')
            seen.add(call_id)
            arguments = http.dump_json(block.get('input'), MAX_TOOL_BYTES, stage='tool')
            calls.append(ToolCall(id=call_id, name=name, arguments=arguments))
        if len(calls) > MAX_TOOL_CALLS:
            http.fail('limit_exceeded', stage='tool', detail='calls')
        return tuple(calls)


def _tokens(value):
    return value if type(value) is int and 0 <= value <= 100_000_000 else 0
