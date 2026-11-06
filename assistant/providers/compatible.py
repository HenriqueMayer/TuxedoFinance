# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Adapter for an endpoint that is compatible with the OpenAI chat API.

The operator allows each base URL (assumption A20). The adapter adds only the
two documented paths to it: ``/chat/completions`` and ``/models``.

Verified against the current official documentation on 2026-11-05:

* ``POST /chat/completions`` with ``stream: true`` answers chunks whose
  ``object`` is ``chat.completion.chunk``. ``choices[0].delta.content`` carries
  the text. ``choices[0].finish_reason`` is ``stop``, ``length``,
  ``tool_calls``, ``content_filter`` or the deprecated ``function_call``. The
  stream ends with the line ``data: [DONE]``.
* ``choices[].delta.tool_calls`` entries carry a required ``index`` and the
  optional ``id``, ``type`` and ``function`` with ``name`` and ``arguments``.
  The documentation does not state how partial arguments are assembled, so
  this adapter joins the fragments of each ``index``, which is the established
  behavior of the official clients.
* Usage arrives only with ``stream_options.include_usage``: one last chunk with
  an empty ``choices`` list and ``prompt_tokens`` and ``completion_tokens``.
* ``GET /models`` answers ``{"object": "list", "data": [{"id", "object",
  "created", "owned_by"}]}``.

A compatible server does not have to support tools. ``probe_tools`` asks the
endpoint with one small request, and a turn that sends tools normalizes a
refusal to ``tools_unsupported``.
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

PROVIDER = 'compatible'
MAX_TOOL_CALLS = 10
FINISH_REASON_MAP = {'stop': 'completed', 'length': 'max_tokens', 'tool_calls': 'tool_calls',
                     'function_call': 'tool_calls', 'content_filter': 'refusal'}
# A status that means the endpoint refuses the request as sent. With tools in
# the request it is reported as missing tool support.
REFUSING_STATUS = frozenset({400, 404, 422, 501})
PROBE_TOOL = {'type': 'function', 'function': {
    'name': 'tuxedo_probe', 'description': 'Reports tool support. It is never called.',
    'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False}}}


def check_response(response):
    """Refuse an answer that is not a bounded 200."""
    if not isinstance(response, http.TransportResponse):
        http.fail('invalid_response', stage='status', detail='shape')
    if response.status == 200:
        return response
    code = http.status_code(response.status)
    if response.status in {400, 404, 422} and isinstance(response.body, dict):
        code = _error_code(response.body, default=code)
    http.fail(code, status=response.status, stage='status', detail='http')


class CompatibleAdapter:
    """One turn of an allowlisted OpenAI-compatible endpoint, as typed events."""

    provider = PROVIDER

    def __init__(self, *, base_url, api_key='', transport=None):
        self.base_url = http.normalize_base_url(base_url)
        if not self.base_url:
            http.fail('endpoint_not_allowed', stage='endpoint', detail='base_url')
        # The key stays wrapped until _headers (assistant.secret).
        self.api_key = wrap(api_key)
        self.transport = transport or http.HTTPTransport()

    def __repr__(self):
        return 'CompatibleAdapter()'

    @property
    def completions_endpoint(self):
        return self.base_url + '/chat/completions'

    @property
    def models_endpoint(self):
        return self.base_url + '/models'

    def capabilities(self):
        # The continuation of this provider is plain chat messages, not opaque
        # provider state, so it reports no continuation support.
        return Capabilities(tools=True, streaming=True, continuation=False, temperature=True,
                            reasoning_efforts=REASONING_EFFORTS)

    @sensitive_variables('key', 'headers')
    def _headers(self, *, stream=False, json_body=False):
        headers = {'Accept': 'text/event-stream' if stream else 'application/json'}
        key = self.api_key.reveal()
        if key:
            if len(key) > 16384 or any(ord(char) < 33 or ord(char) > 126 for char in key):
                http.fail('unauthorized', stage='credential', detail='shape')
            headers['Authorization'] = 'Bearer ' + key
        if json_body:
            headers['Content-Type'] = 'application/json'
        return headers

    def _call(self, method, url, *, data=None, stream=False, cancellation=None):
        return self.transport(method, url, headers=self._headers(stream=stream,
                                                                 json_body=data is not None),
                              data=data, stream=stream, cancellation=cancellation,
                              total_timeout=http.COMPATIBLE_TOTAL_TIMEOUT,
                              allowed_base=self.base_url)

    def list_models(self):
        outside_transaction()
        response = check_response(self._call('GET', self.models_endpoint))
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

    def probe_tools(self, model):
        """Tell whether the endpoint accepts tools. It uses a few tokens."""
        outside_transaction()
        if not valid_model(model):
            http.fail('invalid_model', stage='request', detail='model')
        response = self._call('POST', self.completions_endpoint, data={
            'model': model, 'max_tokens': 1, 'tools': [PROBE_TOOL],
            'messages': [{'role': 'user', 'content': 'ping'}]})
        if not isinstance(response, http.TransportResponse):
            http.fail('invalid_response', stage='probe', detail='shape')
        if response.status in REFUSING_STATUS:
            http.log_failure('tools_unsupported', status=response.status, stage='probe',
                             detail='refused')
            return False
        check_response(response)
        return True

    def turn(self, request, cancellation):
        outside_transaction()
        if not valid_model(request.model):
            http.fail('invalid_model', stage='request', detail='model')
        body = self._body(request)
        response = self._call('POST', self.completions_endpoint, data=body, stream=True,
                              cancellation=cancellation)
        try:
            if (request.tools and isinstance(response, http.TransportResponse)
                    and response.status in REFUSING_STATUS):
                http.fail('tools_unsupported', status=response.status, stage='request',
                          detail='tools')
            check_response(response)
            http.check_content_type(response, 'text/event-stream')
        except AdapterError:
            _close(response.stream if isinstance(response, http.TransportResponse) else None)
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
            'messages': self._messages(request),
            'max_tokens': request.max_output_tokens,
            'stream': True,
            'stream_options': {'include_usage': True},
        }
        if request.reasoning_effort:
            body['reasoning_effort'] = request.reasoning_effort
        if request.temperature is not None:
            body['temperature'] = request.temperature
        if request.tools:
            body['tools'] = [_tool_schema(tool) for tool in request.tools]
        return body

    @staticmethod
    def _messages(request):
        messages = [{'role': 'system', 'content': request.instructions}]
        messages.extend({'role': turn.role, 'content': turn.content} for turn in request.history)
        if request.continuation is None:
            return messages
        if request.continuation.provider != PROVIDER:
            http.fail('request_rejected', stage='continuation', detail='provider')
        state = http.load_json(request.continuation.payload, stage='continuation')
        if not isinstance(state, dict) or state.get('role') != 'assistant':
            http.fail('request_rejected', stage='continuation', detail='shape')
        messages.append(state)
        messages.extend({'role': 'tool', 'tool_call_id': result.call_id,
                         'content': result.content} for result in request.tool_results)
        return messages


def _tool_schema(tool):
    function = {'name': tool['name'], 'parameters': tool['parameters']}
    if tool.get('description'):
        function['description'] = tool['description']
    if tool.get('strict') is not None:
        function['strict'] = bool(tool['strict'])
    return {'type': 'function', 'function': function}


def _close(source):
    if callable(getattr(source, 'close', None)):
        try:
            source.close()
        except Exception:
            pass


class _Reader:
    """Join the chunks of one chat completion stream into typed events."""

    def __init__(self, request):
        self.allowed = {tool['name'] for tool in request.tools}
        self.text = []
        self.calls = {}
        self.finish_reason = ''
        self.input_tokens = 0
        self.output_tokens = 0

    def run(self, source, cancellation):
        deadline = getattr(source, 'deadline', None)
        if not isinstance(deadline, (int, float)):
            deadline = time.monotonic() + http.COMPATIBLE_TOTAL_TIMEOUT
        complete = False
        for payload in http.iter_events(source, cancellation, deadline):
            if payload == b'[DONE]':
                complete = True
                break
            chunk = http.load_json(payload, stage='stream')
            if not isinstance(chunk, dict):
                http.fail('invalid_response', stage='stream', detail='chunk')
            if isinstance(chunk.get('error'), dict):
                http.fail(_error_code(chunk), stage='stream', detail='error')
            self._usage(chunk.get('usage'))
            for text in self._choices(chunk.get('choices')):
                yield TextDelta(text)
        if not complete:
            http.fail('interrupted', stage='stream', detail='eof')
        yield from self._finish()

    def _usage(self, usage):
        if not isinstance(usage, dict):
            return
        self.input_tokens = _tokens(usage.get('prompt_tokens'), self.input_tokens)
        self.output_tokens = _tokens(usage.get('completion_tokens'), self.output_tokens)

    def _choices(self, choices):
        if choices is None:
            return
        if not isinstance(choices, list) or len(choices) > 1:
            # One reply per request: a second choice would be a second answer.
            http.fail('invalid_response', stage='stream', detail='choices')
        for choice in choices:
            if not isinstance(choice, dict):
                http.fail('invalid_response', stage='stream', detail='choice')
            reason = choice.get('finish_reason')
            if isinstance(reason, str) and reason:
                self.finish_reason = reason
            delta = choice.get('delta')
            if delta is None:
                continue
            if not isinstance(delta, dict):
                http.fail('invalid_response', stage='stream', detail='delta')
            content = delta.get('content')
            if content is not None:
                if not isinstance(content, str):
                    http.fail('invalid_response', stage='stream', detail='content')
                if content:
                    self.text.append(content)
                    yield content
            self._tool_deltas(delta.get('tool_calls'))

    def _tool_deltas(self, deltas):
        """Join the fragments of each tool call by its index."""
        if deltas is None:
            return
        if not isinstance(deltas, list) or len(deltas) > MAX_TOOL_CALLS:
            http.fail('invalid_response', stage='tool', detail='tool_calls')
        for delta in deltas:
            if not isinstance(delta, dict):
                http.fail('invalid_response', stage='tool', detail='tool_call')
            index = delta.get('index')
            if type(index) is not int or not 0 <= index < MAX_TOOL_CALLS:
                http.fail('invalid_response', stage='tool', detail='index')
            state = self.calls.setdefault(index, {'id': '', 'name': '', 'arguments': []})
            identifier = delta.get('id')
            if identifier is not None:
                if not valid_call_id(identifier):
                    http.fail('invalid_response', stage='tool', detail='call_id')
                if state['id'] and state['id'] != identifier:
                    http.fail('invalid_response', stage='tool', detail='call_id')
                state['id'] = identifier
            function = delta.get('function')
            if function is None:
                continue
            if not isinstance(function, dict):
                http.fail('invalid_response', stage='tool', detail='function')
            name = function.get('name')
            if name is not None:
                if not isinstance(name, str) or state['name'] and state['name'] != name:
                    http.fail('invalid_response', stage='tool', detail='name')
                state['name'] = name
            arguments = function.get('arguments')
            if arguments is not None:
                if not isinstance(arguments, str):
                    http.fail('invalid_response', stage='tool', detail='arguments')
                state['arguments'].append(arguments)
                if sum(len(part.encode('utf-8')) for part in state['arguments']) > MAX_TOOL_BYTES:
                    http.fail('limit_exceeded', stage='tool', detail='size')

    def _finish(self):
        calls, raw = self._tool_calls()
        if self.input_tokens or self.output_tokens:
            yield UsageEvent(input_tokens=self.input_tokens, output_tokens=self.output_tokens)
        if calls:
            message = {'role': 'assistant', 'content': ''.join(self.text) or None,
                       'tool_calls': raw}
            yield ToolBatch(calls=calls, continuation=Continuation(
                provider=PROVIDER,
                payload=http.dump_json(message, MAX_CONTINUATION_BYTES, stage='continuation')))
            yield FinalEvent('tool_calls')
            return
        if self.finish_reason and self.finish_reason not in FINISH_REASON_MAP:
            http.fail('invalid_response', stage='stream', detail='finish_reason')
        if FINISH_REASON_MAP.get(self.finish_reason) == 'tool_calls':
            # The endpoint announced calls but sent none that can run.
            http.fail('invalid_response', stage='tool', detail='missing')
        yield FinalEvent(FINISH_REASON_MAP.get(self.finish_reason, 'completed'))

    def _tool_calls(self):
        calls, raw, seen = [], [], set()
        for index in sorted(self.calls):
            state = self.calls[index]
            if not state['name'] and not state['arguments'] and not state['id']:
                continue
            if state['name'] not in self.allowed:
                http.fail('invalid_response', stage='tool', detail='name')
            if not valid_call_id(state['id']) or state['id'] in seen:
                http.fail('invalid_response', stage='tool', detail='call_id')
            seen.add(state['id'])
            arguments = ''.join(state['arguments']) or '{}'
            parsed = http.load_json(arguments, stage='tool')
            if not isinstance(parsed, dict):
                http.fail('invalid_response', stage='tool', detail='arguments')
            calls.append(ToolCall(id=state['id'], name=state['name'], arguments=arguments))
            raw.append({'id': state['id'], 'type': 'function',
                        'function': {'name': state['name'], 'arguments': arguments}})
        if len(calls) > MAX_TOOL_CALLS:
            http.fail('limit_exceeded', stage='tool', detail='calls')
        return tuple(calls), raw


def _error_code(chunk, default='provider_error'):
    detail = chunk.get('error')
    code = detail.get('code') if isinstance(detail, dict) else None
    kind = detail.get('type') if isinstance(detail, dict) else None
    mapping = {'rate_limit_exceeded': 'rate_limited', 'invalid_api_key': 'unauthorized',
               'model_not_found': 'invalid_model', 'server_error': 'provider_error',
               'rate_limit_error': 'rate_limited', 'authentication_error': 'unauthorized',
               'invalid_request_error': 'request_rejected'}
    return mapping.get(code if isinstance(code, str) else kind, default)


def _tokens(value, current):
    return value if type(value) is int and 0 <= value <= 100_000_000 else current
