# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The conformance suite that every provider adapter must pass.

One scenario table runs for each adapter through an injected transport. A
scenario states the transcript, how the transport answers and the typed events
that the adapter must produce. No test opens a socket
(docs/v2/assistant.md, "Testing").
"""
from dataclasses import dataclass
import json

from django.test import SimpleTestCase

from assistant.providers.base import (
    AdapterError, CancellationToken, ErrorEvent, FinalEvent, TextDelta, ToolBatch, UsageEvent,
    stream_turn,
)
from assistant.tests.support_providers import (
    KITS, TOOLS, FakeStream, FakeTransport, QuietTransportLogs, json_response, oversized_line,
    stream_response,
)


@dataclass(frozen=True)
class Scenario:
    """One conformance case. ``transcript`` names a method of the kit."""

    name: str
    kind: str = 'stream'
    transcript: str = 'plain_text'
    tools: bool = False
    terminal: str = 'completed'
    failed: bool = False
    text: str | None = None
    usage: bool | None = None
    batch: bool = False
    status: int = 200


SCENARIOS = (
    Scenario('plain text', text='Left to spend: 100.00.', usage=True),
    Scenario('tool batch', transcript='tool_batch', tools=True, terminal='tool_calls',
             batch=True, usage=True),
    Scenario('deltas split across chunks', transcript='split_text', text='Left to spend."'),
    Scenario('empty final output list', transcript='empty_output', text='', usage=True),
    Scenario('missing usage', transcript='missing_usage', usage=False),
    Scenario('end of file inside the stream', transcript='truncated', terminal='interrupted',
             failed=True),
    Scenario('oversized event', kind='oversized', terminal='limit_exceeded', failed=True),
    Scenario('malformed JSON', transcript='malformed_json', terminal='invalid_response',
             failed=True),
    Scenario('duplicate call identifiers', transcript='duplicate_calls', tools=True,
             terminal='invalid_response', failed=True),
    Scenario('unknown tool name', transcript='unknown_tool', tools=True,
             terminal='invalid_response', failed=True),
    Scenario('status 401', kind='status', status=401, terminal='unauthorized', failed=True),
    Scenario('status 403', kind='status', status=403, terminal='permission_denied', failed=True),
    Scenario('status 429', kind='status', status=429, terminal='rate_limited', failed=True),
    Scenario('status 500', kind='status', status=500, terminal='provider_error', failed=True),
    Scenario('status 503', kind='status', status=503, terminal='unavailable', failed=True),
    Scenario('connect timeout', kind='connect_timeout', terminal='timeout', failed=True),
    Scenario('read timeout', kind='read_timeout', terminal='timeout', failed=True),
    Scenario('cancellation between events', kind='cancel_between', terminal='cancelled',
             failed=True),
    Scenario('cancellation inside a read', kind='cancel_read', terminal='cancelled', failed=True),
    Scenario('wrong content type', kind='content_type', terminal='invalid_response', failed=True),
)


class ProviderConformanceTests(QuietTransportLogs, SimpleTestCase):
    """Run the scenario table for every adapter."""

    def _transport(self, kit, scenario, cancellation):
        if scenario.kind == 'status':
            return FakeTransport(json_response({'error': {'type': 'synthetic', 'message': 'x'}},
                                               status=scenario.status))
        if scenario.kind == 'connect_timeout':
            return FakeTransport(AdapterError('timeout'))
        if scenario.kind == 'oversized':
            return FakeTransport(stream_response(oversized_line()))
        if scenario.kind == 'read_timeout':
            return FakeTransport(stream_response(FakeStream(b'', error=TimeoutError())))
        if scenario.kind == 'cancel_read':
            def cancel_on_first_read(count):
                cancellation.cancel()
            return FakeTransport(stream_response(
                FakeStream(getattr(kit, 'plain_text')(), on_read=cancel_on_first_read)))
        payload = getattr(kit, scenario.transcript)()
        if scenario.kind == 'content_type':
            return FakeTransport(stream_response(payload, content_type='text/html'))
        return FakeTransport(stream_response(payload))

    def _events(self, kit, scenario):
        cancellation = CancellationToken()
        transport = self._transport(kit, scenario, cancellation)
        adapter = kit.adapter(transport)
        request = kit.request(tools=TOOLS if scenario.tools else ())
        events = []
        stream = stream_turn(adapter, request, cancellation)
        for event in stream:
            events.append(event)
            if scenario.kind == 'cancel_between' and len(events) == 1:
                cancellation.cancel()
        return events

    def test_scenarios(self):
        for kit in KITS:
            for scenario in SCENARIOS:
                with self.subTest(provider=kit.name, scenario=scenario.name):
                    events = self._events(kit, scenario)
                    self._check(scenario, events)

    def _check(self, scenario, events):
        self.assertTrue(events, 'A turn must produce at least one event.')
        terminal = events[-1]
        self.assertEqual(
            [isinstance(event, (FinalEvent, ErrorEvent)) for event in events],
            [False] * (len(events) - 1) + [True],
            'Exactly one terminal event ends a turn.')
        if scenario.failed:
            self.assertIsInstance(terminal, ErrorEvent)
            self.assertEqual(terminal.code, scenario.terminal)
            return
        self.assertIsInstance(terminal, FinalEvent)
        self.assertEqual(terminal.stop_reason, scenario.terminal)
        if scenario.text is not None:
            text = ''.join(event.text for event in events if isinstance(event, TextDelta))
            self.assertEqual(text, scenario.text)
        if scenario.usage is not None:
            usage = [event for event in events if isinstance(event, UsageEvent)]
            self.assertEqual(bool(usage), scenario.usage)
            if usage:
                self.assertEqual((usage[0].input_tokens, usage[0].output_tokens), (31, 7))
        batches = [event for event in events if isinstance(event, ToolBatch)]
        self.assertEqual(bool(batches), scenario.batch)
        if batches:
            self.assertEqual(len(batches), 1, 'One turn produces one complete tool batch.')
            calls = batches[0].calls
            self.assertEqual([call.name for call in calls], ['get_overview'])
            self.assertEqual({'month': '2026-11'}, _arguments(calls[0]))
            self.assertTrue(batches[0].continuation.payload)

    def test_cancellation_closes_the_stream(self):
        for kit in KITS:
            with self.subTest(provider=kit.name):
                cancellation = CancellationToken()
                source = FakeStream(getattr(kit, 'plain_text')())
                transport = FakeTransport(stream_response(source))
                events = []
                for event in stream_turn(kit.adapter(transport), kit.request(), cancellation):
                    events.append(event)
                    if len(events) == 1:
                        cancellation.cancel()
                self.assertEqual(events[-1], ErrorEvent('cancelled'))
                self.assertTrue(source.closed, 'A cancelled turn closes its stream.')

    def test_every_completed_turn_closes_its_stream(self):
        for kit in KITS:
            with self.subTest(provider=kit.name):
                source = FakeStream(getattr(kit, 'plain_text')())
                transport = FakeTransport(stream_response(source))
                events = list(stream_turn(kit.adapter(transport), kit.request(),
                                          CancellationToken()))
                self.assertEqual(events[-1], FinalEvent('completed'))
                self.assertTrue(source.closed)

    def test_capabilities_and_models_are_typed(self):
        for kit in KITS:
            with self.subTest(provider=kit.name):
                transport = FakeTransport(json_response(kit.models_body()))
                adapter = kit.adapter(transport)
                capabilities = adapter.capabilities()
                self.assertTrue(capabilities.tools and capabilities.streaming)
                models = adapter.list_models()
                self.assertEqual(models[0].slug, 'synthetic-model')
                self.assertEqual(transport.last['method'], 'GET')
                self.assertIsNone(transport.last['data'])

    def test_no_credential_appears_in_events_or_exceptions(self):
        for kit in KITS:
            with self.subTest(provider=kit.name):
                transport = FakeTransport(json_response({'error': {'type': 'x'}}, status=401))
                with self.assertRaises(AdapterError) as failure:
                    adapter = kit.adapter(transport)
                    list(adapter.turn(kit.request(), CancellationToken()))
                text = repr(failure.exception) + str(failure.exception)
                self.assertNotIn('synthetic-key', text)
                self.assertEqual(failure.exception.code, 'unauthorized')


def _arguments(call):
    return json.loads(call.arguments)
