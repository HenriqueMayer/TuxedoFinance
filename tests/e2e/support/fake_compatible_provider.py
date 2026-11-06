#!/usr/bin/env python3
"""Fake OpenAI-compatible provider for the browser tests.

SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0

A small standard-library HTTP server on a loopback address. It answers the two
paths that the compatible adapter uses, below the base URL ``/v1``:

* ``GET /v1/models`` lists one model, ``fake-model``.
* ``POST /v1/chat/completions`` streams ``data: {...}`` chunks with
  ``choices[0].delta.content``, ``delta.tool_calls`` and ``finish_reason``,
  one usage chunk when ``stream_options.include_usage`` is set, and then
  ``data: [DONE]``.

The reply is deterministic. A keyword in the last user message selects it:

* ``markdown``: Markdown with a heading, a list, a table, code, a link, an
  image and raw HTML, for the safe renderer.
* ``accounts``: one tool call to ``list_accounts`` (or the first offered tool)
  when tools are offered, then a text answer after the tool result.
* ``slow``: words with a delay, for the Stop action.
* ``long``: many paragraphs, for the layout of a long reply.
* ``error``: HTTP 429, which the adapter reports as ``rate_limited``.
* anything else: one short sentence.

The server never contacts another host. The runner of the browser tests
(``scripts/run_e2e.py``) starts it, puts its base URL into
``TUXEDO_ASSISTANT_COMPATIBLE_ENDPOINTS`` of the isolated server and stops it.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time

MODEL = 'fake-model'
MARKDOWN_REPLY = (
    '## Your month\n\n'
    'You can still spend **1,250.00** this month. Read the [*guide*](https://example.test/guide).\n\n'
    '- Rent is paid.\n- The card invoice is due on day 17.\n\n'
    '| Category | Spent |\n|---|---:|\n| Food | 420.00 |\n| Transport | 95.50 |\n\n'
    '`left = income - spending`\n\n'
    '![chart](https://tracker.test/pixel.png) <script>window.injected = true</script> '
    '<img src="https://tracker.test/raw.png">\n'
)
LONG_REPLY = '\n\n'.join(
    f'Paragraph {number}: Tuxedo explains one part of the plan in plain words, '
    'with figures from your records and no invented values.' for number in range(1, 13))
SLOW_WORDS = ('Counting ' * 120).split()


def chunk(delta=None, finish=None):
    choice = {'index': 0, 'delta': delta or {}, 'finish_reason': finish}
    return {'id': 'chatcmpl-fake', 'object': 'chat.completion.chunk', 'created': 0, 'model': MODEL,
            'choices': [choice]}


def split(text, size=12):
    return [text[index:index + size] for index in range(0, len(text), size)]


class Handler(BaseHTTPRequestHandler):
    server_version = 'FakeCompatibleProvider/1'

    def log_message(self, format, *args):  # noqa: A002 - standard signature
        pass

    def _json(self, status, payload):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - standard name
        if self.path.rstrip('/') == '/v1/models':
            self._json(200, {'object': 'list', 'data': [
                {'id': MODEL, 'object': 'model', 'created': 0, 'owned_by': 'tuxedo-tests'}]})
        else:
            self._json(404, {'error': {'type': 'not_found'}})

    def do_POST(self):  # noqa: N802 - standard name
        if self.path.rstrip('/') != '/v1/chat/completions':
            self._json(404, {'error': {'type': 'not_found'}})
            return
        length = int(self.headers.get('Content-Length') or 0)
        try:
            body = json.loads(self.rfile.read(length) or b'{}')
        except ValueError:
            self._json(400, {'error': {'type': 'invalid_request_error'}})
            return
        messages = body.get('messages') or []
        question = next((str(item.get('content') or '') for item in reversed(messages)
                         if item.get('role') == 'user'), '').lower()
        if not body.get('stream'):
            # The tool probe of the adapter: a short complete answer.
            self._json(200, {'id': 'chatcmpl-fake', 'object': 'chat.completion', 'model': MODEL,
                             'choices': [{'index': 0, 'finish_reason': 'stop',
                                          'message': {'role': 'assistant', 'content': 'ok'}}]})
            return
        if 'error' in question:
            self._json(429, {'error': {'type': 'rate_limit_error', 'code': 'rate_limit_exceeded'}})
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        try:
            self._stream(body, messages, question)
        except (BrokenPipeError, ConnectionResetError):
            # The client stopped reading, for example after Stop.
            return

    def _send(self, payload, delay=0.0):
        if delay:
            time.sleep(delay)
        data = payload if isinstance(payload, str) else json.dumps(payload)
        self.wfile.write(f'data: {data}\n\n'.encode('utf-8'))
        self.wfile.flush()

    def _text(self, text, *, delay=0.0, size=12):
        for part in split(text, size):
            self._send(chunk({'content': part}), delay)

    def _finish(self, body, reason, usage=(42, 17)):
        self._send(chunk(finish=reason))
        if (body.get('stream_options') or {}).get('include_usage'):
            self._send({'id': 'chatcmpl-fake', 'object': 'chat.completion.chunk', 'model': MODEL,
                        'choices': [], 'usage': {'prompt_tokens': usage[0], 'completion_tokens': usage[1],
                                                 'total_tokens': sum(usage)}})
        self._send('[DONE]')

    def _stream(self, body, messages, question):
        self._send(chunk({'role': 'assistant', 'content': ''}))
        tools = [tool.get('function', {}).get('name') for tool in body.get('tools') or []]
        if 'accounts' in question and tools:
            if messages and messages[-1].get('role') == 'tool':
                self._text('You have one checking account. Its balance comes from the tool result.')
                self._finish(body, 'stop', usage=(180, 24))
                return
            name = 'list_accounts' if 'list_accounts' in tools else tools[0]
            self._send(chunk({'tool_calls': [{'index': 0, 'id': 'call-fake-1', 'type': 'function',
                                              'function': {'name': name, 'arguments': ''}}]}))
            self._send(chunk({'tool_calls': [{'index': 0, 'function': {'arguments': '{}'}}]}))
            self._finish(body, 'tool_calls', usage=(150, 12))
            return
        if 'markdown' in question:
            self._text(MARKDOWN_REPLY)
        elif 'slow' in question:
            for word in SLOW_WORDS:
                self._send(chunk({'content': word + ' '}), delay=0.25)
        elif 'long' in question:
            self._text(LONG_REPLY, size=40)
        else:
            self._text('Hello from the fake provider. Your question arrived.')
        self._finish(body, 'stop')


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--port', type=int, required=True)
    options = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', options.port), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
