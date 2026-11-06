# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Adapter for the OpenAI Responses API.

Verified against the current official documentation on 2026-11-05:

* ``POST /v1/responses`` with ``stream: true`` answers server-sent events whose
  payload repeats its own ``type``. The events this adapter needs are
  ``response.output_text.delta``, ``response.output_item.done``,
  ``response.completed``, ``response.incomplete``, ``response.failed`` and
  ``error``.
* A function tool is ``{"type": "function", "name", "description",
  "parameters", "strict"}``. The model answers a ``function_call`` output item
  with ``call_id``, ``name`` and ``arguments`` as JSON text. A result returns as
  a ``function_call_output`` item with ``call_id`` and ``output``.
* With ``store: false`` the reasoning items in ``output`` already carry
  ``encrypted_content``; ``include: ["reasoning.encrypted_content"]`` stays
  accepted for compatibility. The next round repeats every output item of the
  last turn, unchanged, before the results. This adapter keeps those items as
  the opaque continuation.
* ``reasoning.effort`` accepts ``none``, ``minimal``, ``low``, ``medium``,
  ``high``, ``xhigh`` and ``max``; each model accepts a subset and answers 400
  for the others. The adapter sends the user value and normalizes a rejection.
"""
import time

from django.views.decorators.debug import sensitive_variables

from assistant.providers.base import (
    MAX_CONTINUATION_BYTES, MAX_TOOL_BYTES, REASONING_EFFORTS, AdapterError, Capabilities, Continuation, FinalEvent,
    ModelInfo, TextDelta, ToolBatch, ToolCall, UsageEvent, outside_transaction, valid_call_id,
    valid_model,
)
from assistant.providers import transport as http
from assistant.secret import wrap

PROVIDER = 'openai'
BASE_URL = 'https://api.openai.com'
RESPONSES_ENDPOINT = BASE_URL + '/v1/responses'
MODELS_ENDPOINT = BASE_URL + '/v1/models'
MAX_OUTPUT_ITEMS = 32
MAX_TOOL_CALLS = 10

# Only these machine values may cross the transport boundary. A provider
# message or detail can repeat submitted private text.
ERROR_CODE_MAP = {
    'model_not_found': 'invalid_model',
    'missing_required_parameter': 'request_rejected',
    'invalid_value': 'request_rejected',
    'invalid_type': 'request_rejected',
    'unsupported_parameter': 'request_rejected',
    'unsupported_value': 'request_rejected',
    'unknown_parameter': 'request_rejected',
    'rate_limit_exceeded': 'rate_limited',
    'insufficient_quota': 'rate_limited',
    'server_error': 'provider_error',
    'invalid_api_key': 'unauthorized',
}
ERROR_PARAMETERS = frozenset({'model', 'input', 'instructions', 'store', 'stream', 'tools',
                              'include', 'reasoning', 'reasoning.effort', 'temperature',
                              'max_output_tokens'})


def safe_error(body):
    """Return the machine values of an error body: a code and a parameter name."""
    detail = body.get('error') if isinstance(body, dict) else None
    if not isinstance(detail, dict):
        return {}
    result = {}
    code = detail.get('code') or detail.get('type')
    if isinstance(code, str) and code in ERROR_CODE_MAP:
        result['code'] = code
    parameter = detail.get('param')
    if isinstance(parameter, str) and parameter in ERROR_PARAMETERS:
        result['param'] = parameter
    return result


def error_code(body, default='provider_error'):
    detail = safe_error(body)
    if detail.get('param', '').startswith('reasoning'):
        return 'invalid_reasoning_effort'
    return ERROR_CODE_MAP.get(detail.get('code'), default)


def check_response(response):
    """Refuse an answer that is not a bounded 200.

    An admission failure takes its code from the status. For a rejected
    request the machine code of the body is more exact, for example a model
    that does not exist or a reasoning effort that this model does not accept.
    """
    if not isinstance(response, http.TransportResponse):
        http.fail('invalid_response', stage='status', detail='shape')
    if response.status == 200:
        return response
    code = http.status_code(response.status)
    if response.status in {400, 404, 422}:
        code = error_code(response.body, default=code)
    http.fail(code, status=response.status, stage='status', detail='http')


@sensitive_variables('api_key')
def check_key(api_key):
    """A key reaches only the Authorization header. A bad shape never opens a socket."""
    if (not isinstance(api_key, str) or not api_key or len(api_key) > 16384
            or any(ord(char) < 33 or ord(char) > 126 for char in api_key)):
        http.fail('unauthorized', stage='credential', detail='shape')


class OpenAIAdapter:
    """One turn of the OpenAI Responses API, as typed events."""

    provider = PROVIDER

    def __init__(self, *, api_key='', base_url='', transport=None):
        # The key stays wrapped until _headers (assistant.secret).
        self.api_key = wrap(api_key)
        self.transport = transport or http.HTTPTransport()
        if base_url:
            # The endpoints are fixed. A user-chosen host is a request to an
            # address the operator did not allow.
            http.fail('endpoint_not_allowed', stage='endpoint', detail='fixed')

    def __repr__(self):
        return 'OpenAIAdapter()'

    def capabilities(self):
        return Capabilities(tools=True, streaming=True, continuation=True, temperature=True,
                            reasoning_efforts=REASONING_EFFORTS)

    @sensitive_variables('key', 'headers')
    def _headers(self, *, stream=False, json_body=False):
        key = self.api_key.reveal()
        check_key(key)
        headers = {'Authorization': 'Bearer ' + key,
                   'Accept': 'text/event-stream' if stream else 'application/json'}
        if json_body:
            headers['Content-Type'] = 'application/json'
        return headers

    def list_models(self):
        """Return the models of the authenticated account, in the server order."""
        outside_transaction()
        response = check_response(self.transport('GET', MODELS_ENDPOINT,
                                                 headers=self._headers()))
        http.check_content_type(response, 'application/json')
        rows = response.body.get('data') if isinstance(response.body, dict) else None
        if not isinstance(rows, list) or len(rows) > 400:
            http.fail('invalid_response', stage='models', detail='shape')
        models, seen = [], set()
        for row in rows:
            if not isinstance(row, dict):
                http.fail('invalid_response', stage='models', detail='row')
            slug = row.get('id')
            if not valid_model(slug) or slug in seen:
                continue
            seen.add(slug)
            models.append(ModelInfo(slug=slug, label=slug))
        return tuple(models)

    def turn(self, request, cancellation):
        """Yield the events of one model turn. One terminal event always ends it."""
        outside_transaction()
        if not valid_model(request.model):
            http.fail('invalid_model', stage='request', detail='model')
        body = self._body(request)
        response = self.transport('POST', RESPONSES_ENDPOINT, headers=self._headers(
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
        """Build the request body. ``store: false`` keeps no copy on the provider."""
        body = {
            'model': request.model,
            'instructions': request.instructions,
            'input': self._input(request),
            'max_output_tokens': request.max_output_tokens,
            'store': False,
            'stream': True,
        }
        if request.reasoning_effort:
            # An empty value means the provider default, never an inferred one.
            body['reasoning'] = {'effort': request.reasoning_effort}
        if request.temperature is not None:
            body['temperature'] = request.temperature
        if request.tools:
            body['tools'] = [_tool_schema(tool) for tool in request.tools]
            # Keep the legacy include value: it still asks for encrypted
            # reasoning on accounts whose default differs.
            body['include'] = ['reasoning.encrypted_content']
        return body

    @staticmethod
    def _input(request):
        items = [{'role': turn.role, 'content': turn.content} for turn in request.history]
        if request.continuation is None:
            return items
        if request.continuation.provider != PROVIDER:
            http.fail('request_rejected', stage='continuation', detail='provider')
        state = http.load_json(request.continuation.payload, stage='continuation')
        if not isinstance(state, list) or len(state) > MAX_OUTPUT_ITEMS:
            http.fail('request_rejected', stage='continuation', detail='shape')
        # The stateless continuation repeats every returned item of the last
        # turn, unchanged, and then the results of its calls.
        results = [{'type': 'function_call_output', 'call_id': result.call_id,
                    'output': result.content} for result in request.tool_results]
        return [*items, *state, *results]


def _tool_schema(tool):
    schema = {'type': 'function', 'name': tool['name'], 'parameters': tool['parameters']}
    if tool.get('description'):
        schema['description'] = tool['description']
    if tool.get('strict') is not None:
        schema['strict'] = bool(tool['strict'])
    return schema


def _close(source):
    if callable(getattr(source, 'close', None)):
        try:
            source.close()
        except Exception:
            # A close failure must not replace the terminal event, and the
            # exception text can hold credential or provider material.
            pass


class _Reader:
    """Parse one Responses stream into typed events."""

    def __init__(self, request):
        self.request = request
        self.allowed = {tool['name'] for tool in request.tools}
        self.done_items = {}
        self.function_indexes = set()
        self.unindexed = False

    def run(self, source, cancellation):
        deadline = getattr(source, 'deadline', None)
        if not isinstance(deadline, (int, float)):
            deadline = time.monotonic() + http.TOTAL_TIMEOUT
        for payload in http.iter_events(source, cancellation, deadline):
            if payload == b'[DONE]':
                # The Responses stream ends with response.completed. A sentinel
                # instead means the turn was cut before its result.
                http.fail('interrupted', stage='stream', detail='sentinel')
            event = http.load_json(payload, stage='stream')
            if not isinstance(event, dict):
                http.fail('invalid_response', stage='stream', detail='event')
            kind = event.get('type')
            if kind == 'response.output_text.delta':
                delta = event.get('delta')
                if not isinstance(delta, str):
                    http.fail('invalid_response', stage='stream', detail='delta')
                if delta:
                    yield TextDelta(delta)
            elif _function_event(kind, event):
                self._mark_function(event)
            elif kind == 'response.output_item.done':
                self._remember(event)
            elif kind == 'response.completed':
                yield from self._completed(event.get('response'))
                return
            elif kind == 'response.incomplete':
                yield from self._incomplete(event.get('response'))
                return
            elif kind in {'response.failed', 'error'}:
                detail = event if kind == 'error' else event.get('response')
                http.fail(error_code({'error': detail.get('error')}
                                     if isinstance(detail, dict) else None),
                          stage='stream', detail='failed')
        http.fail('interrupted', stage='stream', detail='eof')

    def _mark_function(self, event):
        index = event.get('output_index')
        if type(index) is int and 0 <= index < MAX_OUTPUT_ITEMS:
            self.function_indexes.add(index)
        else:
            self.unindexed = True
        if event.get('type') == 'response.output_item.done':
            self._remember(event)

    def _remember(self, event):
        """Keep one completed output item. Only a complete item is executable."""
        index, item = event.get('output_index'), event.get('item')
        if (type(index) is not int or not 0 <= index < MAX_OUTPUT_ITEMS or index in self.done_items
                or not isinstance(item, dict) or item.get('status', 'completed') != 'completed'):
            http.fail('invalid_response', stage='stream', detail='item')
        self.done_items[index] = item
        http.dump_json(list(self.done_items.values()), MAX_CONTINUATION_BYTES, stage='continuation')

    def _incomplete(self, response):
        reason = ''
        if isinstance(response, dict) and isinstance(response.get('incomplete_details'), dict):
            reason = response['incomplete_details'].get('reason') or ''
        yield from _usage(response)
        if reason == 'max_output_tokens':
            yield FinalEvent('max_tokens')
            return
        http.fail('incomplete', stage='stream', detail='incomplete')

    def _completed(self, response):
        items = self._output(response)
        yield from _usage(response)
        calls = self._tool_calls(items)
        if calls:
            yield ToolBatch(calls=calls, continuation=Continuation(
                provider=PROVIDER,
                payload=http.dump_json(items, MAX_CONTINUATION_BYTES, stage='continuation')))
            yield FinalEvent('tool_calls')
            return
        yield FinalEvent('refusal' if _refused(items) else 'completed')

    def _output(self, response):
        """Return the output items of a completed response.

        A repeated final snapshot must agree with the items the stream closed.
        A compact ``response.completed`` without ``output`` is accepted only
        when every observed slot is closed, so no partial item is executed.
        """
        if (not isinstance(response, dict) or response.get('status', 'completed') != 'completed'
                or response.get('error') is not None
                or response.get('incomplete_details') is not None):
            http.fail('invalid_response', stage='completed', detail='status')
        items = response.get('output', [])
        if (not isinstance(items, list) or len(items) > MAX_OUTPUT_ITEMS
                or not all(isinstance(item, dict) for item in items)):
            http.fail('invalid_response', stage='completed', detail='output')
        if items:
            if any(index >= len(items) or item != items[index]
                   for index, item in self.done_items.items()):
                http.fail('invalid_response', stage='completed', detail='conflict')
        elif self.done_items:
            if (self.unindexed or set(self.done_items) != set(range(len(self.done_items)))
                    or any(index not in self.done_items
                           or self.done_items[index].get('type') != 'function_call'
                           for index in self.function_indexes)):
                http.fail('invalid_response', stage='completed', detail='missing')
            items = [self.done_items[index] for index in range(len(self.done_items))]
        if any(index >= len(items) or items[index].get('type') != 'function_call'
               for index in self.function_indexes):
            http.fail('invalid_response', stage='completed', detail='missing')
        return items

    def _tool_calls(self, items):
        calls, seen = [], set()
        for item in items:
            if item.get('type') != 'function_call':
                continue
            call_id, name = item.get('call_id'), item.get('name')
            arguments = item.get('arguments')
            if not isinstance(name, str) or name not in self.allowed:
                http.fail('invalid_response', stage='tool', detail='name')
            if not valid_call_id(call_id) or call_id in seen:
                http.fail('invalid_response', stage='tool', detail='call_id')
            if not isinstance(arguments, str):
                http.fail('invalid_response', stage='tool', detail='arguments')
            if len(arguments.encode('utf-8')) > MAX_TOOL_BYTES:
                http.fail('limit_exceeded', stage='tool', detail='size')
            parsed = http.load_json(arguments, stage='tool')
            if not isinstance(parsed, dict):
                http.fail('invalid_response', stage='tool', detail='arguments')
            seen.add(call_id)
            calls.append(ToolCall(id=call_id, name=name, arguments=arguments))
        if len(calls) > MAX_TOOL_CALLS:
            http.fail('limit_exceeded', stage='tool', detail='calls')
        return tuple(calls)


def _function_event(kind, event):
    """Tell whether one stream event announces a tool call."""
    if not isinstance(kind, str):
        return False
    if kind.startswith('response.function_call_arguments.'):
        return True
    item = event.get('item')
    return (kind in {'response.output_item.added', 'response.output_item.done'}
            and isinstance(item, dict) and item.get('type') == 'function_call')


def _refused(items):
    for item in items:
        if item.get('type') != 'message':
            continue
        content = item.get('content')
        if isinstance(content, list) and any(
                isinstance(part, dict) and part.get('type') == 'refusal' for part in content):
            return True
    return False


def _usage(response):
    """Yield the usage of one turn. A missing or partial usage block is accepted."""
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return
    values = []
    for key in ('input_tokens', 'output_tokens'):
        value = usage.get(key, 0)
        values.append(value if type(value) is int and 0 <= value <= 100_000_000 else 0)
    if any(values):
        yield UsageEvent(input_tokens=values[0], output_tokens=values[1])
