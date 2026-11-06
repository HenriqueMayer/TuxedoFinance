# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Synthetic transports and transcripts for the provider tests.

No test opens a socket: every adapter receives an injected transport that
answers from bytes in this module. A kit holds, for one provider, the request
builder and one transcript for each conformance scenario.
"""
import json
import logging

from assistant.providers import anthropic, compatible, openai
from assistant.providers.base import AdapterError, ChatTurn, TurnRequest
from assistant.providers.transport import MAX_EVENT_BYTES, TransportResponse

API_KEY = 'synthetic-key-not-a-credential'
COMPATIBLE_BASE = 'http://127.0.0.1:11434/v1'
TOOLS = ({'name': 'get_overview', 'description': 'Monthly overview.',
          'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False},
          'strict': True},)


TRANSPORT_LOGGER = 'assistant.providers.transport'


class QuietTransportLogs:
    """Keep the expected failure records of a scenario out of the test output.

    A test that checks a log record enables the logger again with
    ``self.assertLogs``, which needs ``quiet=False``.
    """

    quiet = True

    def setUp(self):
        super().setUp()
        if self.quiet:
            logger = logging.getLogger(TRANSPORT_LOGGER)
            previous = logger.disabled
            logger.disabled = True
            self.addCleanup(setattr, logger, 'disabled', previous)


def make_request(*, tools=(), continuation=None, tool_results=(), **changes):
    """Return a bounded turn request for the tests."""
    values = {
        'instructions': 'You are Tuxedo, the financial assistant.',
        'model': 'synthetic-model',
        'max_output_tokens': 1024,
        'history': (ChatTurn('user', 'How much is left to spend?'),),
        'tools': tools,
        'continuation': continuation,
        'tool_results': tool_results,
    }
    values.update(changes)
    return TurnRequest(**values)


def sse(*events):
    """Return a server-sent event body from JSON event objects."""
    return b''.join(b'data: ' + json.dumps(event).encode('utf-8') + b'\n\n' for event in events)


def sse_lines(*payloads):
    """Return a body from ready data payloads, one event for each payload."""
    parts = []
    for payload in payloads:
        raw = payload if isinstance(payload, bytes) else payload.encode('utf-8')
        parts.append(b''.join(b'data: ' + line + b'\n' for line in raw.split(b'\n')) + b'\n')
    return b''.join(parts)


class FakeStream:
    """A readable, closeable body with failure injection.

    ``on_read`` runs before each line is returned, so a test can cancel the
    turn inside a read. ``error`` is raised when the body is exhausted instead
    of returning end of file.
    """

    def __init__(self, payload=b'', *, error=None, on_read=None, deadline=None):
        self.payload = payload
        self.error = error
        self.on_read = on_read
        self.deadline = deadline
        self.position = 0
        self.closed = False
        self.reads = 0

    def _before(self):
        if self.closed:
            raise OSError('The stream is closed.')
        self.reads += 1
        if self.on_read is not None:
            self.on_read(self.reads)

    def readline(self, limit):
        self._before()
        if self.position >= len(self.payload):
            if self.error is not None:
                raise self.error
            return b''
        end = self.payload.find(b'\n', self.position, self.position + limit)
        end = end + 1 if end >= 0 else min(len(self.payload), self.position + limit)
        line, self.position = self.payload[self.position:end], end
        return line

    def read(self, limit):
        self._before()
        end = min(len(self.payload), self.position + limit)
        block, self.position = self.payload[self.position:end], end
        return block

    def close(self):
        self.closed = True


class FakeTransport:
    """Answer scripted responses and record every call.

    A scripted item is a ``TransportResponse``, an ``AdapterError`` to raise or
    a callable that takes the call keywords and returns one of those.
    """

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, *, headers, data=None, stream=False, cancellation=None,
                 deadline=None, total_timeout=None, allowed_base=None):
        call = {'method': method, 'url': url, 'headers': dict(headers), 'data': data,
                'stream': stream, 'total_timeout': total_timeout, 'allowed_base': allowed_base}
        self.calls.append(call)
        item = self.responses[min(len(self.calls), len(self.responses)) - 1]
        if callable(item) and not isinstance(item, TransportResponse):
            item = item(call)
        if isinstance(item, AdapterError):
            raise item
        return item

    @property
    def last(self):
        return self.calls[-1]


def json_response(body, *, status=200, content_type='application/json'):
    return TransportResponse(status, content_type=content_type, body=body)


def stream_response(payload, *, status=200, content_type='text/event-stream', **stream_options):
    source = payload if isinstance(payload, FakeStream) else FakeStream(payload, **stream_options)
    return TransportResponse(status, content_type=content_type, stream=source)


def oversized_line():
    """Return one event that is larger than the event bound."""
    return b'data: ' + b'x' * (MAX_EVENT_BYTES + 16) + b'\n\n'


class Kit:
    """One provider under the conformance suite."""

    name = ''
    tool_name = 'get_overview'
    call_id = 'call-0001'

    def adapter(self, transport):
        raise NotImplementedError

    def request(self, **changes):
        return make_request(**changes)

    # One transcript for each conformance scenario.
    def plain_text(self):
        raise NotImplementedError

    def tool_batch(self):
        raise NotImplementedError

    def split_text(self):
        raise NotImplementedError

    def empty_output(self):
        raise NotImplementedError

    def missing_usage(self):
        raise NotImplementedError

    def truncated(self):
        raise NotImplementedError

    def malformed_json(self):
        return sse_lines(b'{"type": "response.completed"')

    def duplicate_calls(self):
        raise NotImplementedError

    def unknown_tool(self):
        raise NotImplementedError

    def models_body(self):
        raise NotImplementedError


class OpenAIKit(Kit):
    name = 'openai'

    def adapter(self, transport):
        return openai.OpenAIAdapter(api_key=API_KEY, transport=transport)

    @staticmethod
    def _call_item(call_id, name='get_overview', arguments='{"month": "2026-11"}'):
        return {'type': 'function_call', 'call_id': call_id, 'name': name,
                'arguments': arguments, 'status': 'completed'}

    @staticmethod
    def _completed(output, usage=True):
        event = {'type': 'response.completed',
                 'response': {'status': 'completed', 'output': output}}
        if usage:
            event['response']['usage'] = {'input_tokens': 31, 'output_tokens': 7}
        return event

    def plain_text(self):
        return sse({'type': 'response.output_text.delta', 'delta': 'Left to spend: '},
                   {'type': 'response.output_text.delta', 'delta': '100.00.'},
                   self._completed([{'type': 'message', 'role': 'assistant', 'content': [
                       {'type': 'output_text', 'text': 'Left to spend: 100.00.'}]}]))

    def tool_batch(self):
        item = self._call_item(self.call_id)
        return sse({'type': 'response.output_item.added', 'output_index': 0,
                    'item': {'type': 'function_call'}},
                   {'type': 'response.output_item.done', 'output_index': 0, 'item': item},
                   self._completed([item]))

    def split_text(self):
        return sse_lines(
            json.dumps({'type': 'response.output_text.delta', 'delta': 'Le'}),
            b'{"type": "response.output_text.delta",\n "delta": "ft to "}',
            json.dumps({'type': 'response.output_text.delta', 'delta': 'spend."'}),
            json.dumps(self._completed([])),
        )

    def empty_output(self):
        return sse(self._completed([]))

    def missing_usage(self):
        return sse(self._completed([], usage=False))

    def truncated(self):
        return sse({'type': 'response.output_text.delta', 'delta': 'Left'})

    def duplicate_calls(self):
        items = [self._call_item(self.call_id), self._call_item(self.call_id)]
        return sse(self._completed(items))

    def unknown_tool(self):
        return sse(self._completed([self._call_item(self.call_id, name='list_secrets')]))

    def models_body(self):
        return {'object': 'list', 'data': [
            {'id': 'synthetic-model', 'object': 'model', 'created': 1, 'owned_by': 'tests'},
            {'id': 'other-model', 'object': 'model', 'created': 2, 'owned_by': 'tests'}]}


class AnthropicKit(Kit):
    name = 'anthropic'
    call_id = 'toolu_0001'

    def adapter(self, transport):
        return anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)

    @staticmethod
    def _start(usage=True):
        message = {'type': 'message', 'role': 'assistant', 'content': []}
        if usage:
            message['usage'] = {'input_tokens': 31, 'output_tokens': 1}
        return {'type': 'message_start', 'message': message}

    @staticmethod
    def _end(stop_reason='end_turn', usage=True):
        delta = {'type': 'message_delta', 'delta': {'stop_reason': stop_reason}}
        if usage:
            delta['usage'] = {'output_tokens': 7}
        return (delta, {'type': 'message_stop'})

    def plain_text(self):
        return sse(self._start(),
                   {'type': 'content_block_start', 'index': 0,
                    'content_block': {'type': 'text', 'text': ''}},
                   {'type': 'ping'},
                   {'type': 'content_block_delta', 'index': 0,
                    'delta': {'type': 'text_delta', 'text': 'Left to spend: '}},
                   {'type': 'content_block_delta', 'index': 0,
                    'delta': {'type': 'text_delta', 'text': '100.00.'}},
                   {'type': 'content_block_stop', 'index': 0},
                   *self._end())

    def tool_batch(self, call_id=None, name='get_overview'):
        identifier = call_id or self.call_id
        return sse(self._start(),
                   {'type': 'content_block_start', 'index': 0,
                    'content_block': {'type': 'thinking', 'thinking': '', 'signature': ''}},
                   {'type': 'content_block_delta', 'index': 0,
                    'delta': {'type': 'thinking_delta', 'thinking': 'Check the month.'}},
                   {'type': 'content_block_delta', 'index': 0,
                    'delta': {'type': 'signature_delta', 'signature': 'synthetic-signature'}},
                   {'type': 'content_block_stop', 'index': 0},
                   {'type': 'content_block_start', 'index': 1,
                    'content_block': {'type': 'tool_use', 'id': identifier, 'name': name,
                                      'input': {}}},
                   {'type': 'content_block_delta', 'index': 1,
                    'delta': {'type': 'input_json_delta', 'partial_json': '{"month":'}},
                   {'type': 'content_block_delta', 'index': 1,
                    'delta': {'type': 'input_json_delta', 'partial_json': ' "2026-11"}'}},
                   {'type': 'content_block_stop', 'index': 1},
                   *self._end('tool_use'))

    def split_text(self):
        return sse_lines(
            json.dumps(self._start()),
            json.dumps({'type': 'content_block_start', 'index': 0,
                        'content_block': {'type': 'text', 'text': ''}}),
            json.dumps({'type': 'content_block_delta', 'index': 0,
                        'delta': {'type': 'text_delta', 'text': 'Le'}}),
            b'{"type": "content_block_delta", "index": 0,\n "delta": {"type": "text_delta",'
            b' "text": "ft to "}}',
            json.dumps({'type': 'content_block_delta', 'index': 0,
                        'delta': {'type': 'text_delta', 'text': 'spend."'}}),
            json.dumps({'type': 'content_block_stop', 'index': 0}),
            *[json.dumps(event) for event in self._end()],
        )

    def empty_output(self):
        return sse(self._start(), *self._end())

    def missing_usage(self):
        return sse(self._start(usage=False), *self._end(usage=False))

    def truncated(self):
        return sse(self._start(),
                   {'type': 'content_block_start', 'index': 0,
                    'content_block': {'type': 'text', 'text': ''}},
                   {'type': 'content_block_delta', 'index': 0,
                    'delta': {'type': 'text_delta', 'text': 'Left'}})

    def duplicate_calls(self):
        return sse(self._start(),
                   *self._tool_use_block(0, self.call_id),
                   *self._tool_use_block(1, self.call_id),
                   *self._end('tool_use'))

    @staticmethod
    def _tool_use_block(index, call_id, name='get_overview'):
        return ({'type': 'content_block_start', 'index': index,
                 'content_block': {'type': 'tool_use', 'id': call_id, 'name': name, 'input': {}}},
                {'type': 'content_block_delta', 'index': index,
                 'delta': {'type': 'input_json_delta', 'partial_json': '{}'}},
                {'type': 'content_block_stop', 'index': index})

    def unknown_tool(self):
        return self.tool_batch(name='list_secrets')

    def models_body(self):
        return {'data': [
            {'type': 'model', 'id': 'synthetic-model', 'display_name': 'Synthetic model',
             'lifecycle': 'active', 'capabilities': {'effort': {
                 'supported': True, 'low': {'supported': True}, 'medium': {'supported': True},
                 'high': {'supported': True}, 'xhigh': {'supported': False},
                 'max': {'supported': False}}}},
            {'type': 'model', 'id': 'retired-model', 'display_name': 'Retired',
             'lifecycle': 'retired'},
        ], 'has_more': False, 'first_id': 'synthetic-model', 'last_id': 'retired-model'}


class CompatibleKit(Kit):
    name = 'compatible'
    call_id = 'call_abc'

    def adapter(self, transport):
        return compatible.CompatibleAdapter(base_url=COMPATIBLE_BASE, api_key=API_KEY,
                                            transport=transport)

    @staticmethod
    def _chunk(delta=None, finish_reason=None):
        choice = {'index': 0, 'delta': delta if delta is not None else {},
                  'finish_reason': finish_reason}
        return {'id': 'chatcmpl-1', 'object': 'chat.completion.chunk', 'model': 'synthetic-model',
                'choices': [choice]}

    @staticmethod
    def _usage_chunk():
        return {'id': 'chatcmpl-1', 'object': 'chat.completion.chunk', 'choices': [],
                'usage': {'prompt_tokens': 31, 'completion_tokens': 7, 'total_tokens': 38}}

    def plain_text(self):
        return sse(self._chunk({'role': 'assistant', 'content': ''}),
                   self._chunk({'content': 'Left to spend: '}),
                   self._chunk({'content': '100.00.'}),
                   self._chunk({}, 'stop'),
                   self._usage_chunk()) + b'data: [DONE]\n\n'

    def tool_batch(self, call_id=None, name='get_overview'):
        identifier = call_id or self.call_id
        return sse(self._chunk({'role': 'assistant', 'content': ''}),
                   self._chunk({'tool_calls': [{'index': 0, 'id': identifier, 'type': 'function',
                                                'function': {'name': name, 'arguments': ''}}]}),
                   self._chunk({'tool_calls': [
                       {'index': 0, 'function': {'arguments': '{"month":'}}]}),
                   self._chunk({'tool_calls': [
                       {'index': 0, 'function': {'arguments': ' "2026-11"}'}}]}),
                   self._chunk({}, 'tool_calls'),
                   self._usage_chunk()) + b'data: [DONE]\n\n'

    def split_text(self):
        return sse_lines(
            json.dumps(self._chunk({'content': 'Le'})),
            json.dumps(self._chunk({'content': 'ft to '})).encode('utf-8').replace(
                b'"choices"', b'\n"choices"'),
            json.dumps(self._chunk({'content': 'spend."'})),
            json.dumps(self._chunk({}, 'stop')),
            json.dumps(self._usage_chunk()),
            b'[DONE]',
        )

    def empty_output(self):
        return sse(self._chunk({}, 'stop'), self._usage_chunk()) + b'data: [DONE]\n\n'

    def missing_usage(self):
        return sse(self._chunk({'content': ''}), self._chunk({}, 'stop')) + b'data: [DONE]\n\n'

    def truncated(self):
        return sse(self._chunk({'content': 'Left'}))

    def duplicate_calls(self):
        return sse(self._chunk({'tool_calls': [
            {'index': 0, 'id': self.call_id, 'function': {'name': 'get_overview',
                                                          'arguments': '{}'}},
            {'index': 1, 'id': self.call_id, 'function': {'name': 'get_overview',
                                                          'arguments': '{}'}}]}),
            self._chunk({}, 'tool_calls')) + b'data: [DONE]\n\n'

    def unknown_tool(self):
        return self.tool_batch(name='list_secrets')

    def models_body(self):
        return {'object': 'list', 'data': [
            {'id': 'synthetic-model', 'object': 'model', 'created': 1, 'owned_by': 'local'}]}


KITS = (OpenAIKit(), AnthropicKit(), CompatibleKit())
