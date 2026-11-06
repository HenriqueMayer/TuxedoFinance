# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Anthropic Messages adapter: request body, thinking continuation, failures."""
import json

from django.test import SimpleTestCase

from assistant.providers import anthropic
from assistant.providers.base import (
    AdapterError, CancellationToken, Continuation, FinalEvent, ToolBatch, ToolResult, UsageEvent,
)
from assistant.tests.support_providers import (
    API_KEY, TOOLS, TRANSPORT_LOGGER, AnthropicKit, FakeTransport, QuietTransportLogs,
    json_response, sse, stream_response,
)


class AnthropicRequestTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = AnthropicKit()

    def send(self, request, payload=None):
        transport = FakeTransport(stream_response(payload or self.kit.plain_text()))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        events = list(adapter.turn(request, CancellationToken()))
        return transport.last, events

    def test_the_headers_carry_the_key_and_the_pinned_api_version(self):
        call, _ = self.send(self.kit.request())
        self.assertEqual(call['headers']['x-api-key'], API_KEY)
        self.assertEqual(call['headers']['anthropic-version'], anthropic.API_VERSION)
        self.assertEqual(call['headers']['Accept'], 'text/event-stream')
        self.assertNotIn('Authorization', call['headers'])

    def test_the_body_uses_the_documented_field_names(self):
        call, _ = self.send(self.kit.request())
        self.assertEqual(call['url'], anthropic.MESSAGES_ENDPOINT)
        self.assertEqual(call['data']['max_tokens'], 1024)
        self.assertEqual(call['data']['system'], 'You are Tuxedo, the financial assistant.')
        self.assertIs(call['data']['stream'], True)
        self.assertEqual(call['data']['messages'], [
            {'role': 'user', 'content': [{'type': 'text',
                                          'text': 'How much is left to spend?'}]}])

    def test_a_tool_schema_uses_the_input_schema_field(self):
        call, _ = self.send(self.kit.request(tools=TOOLS))
        self.assertEqual(call['data']['tools'], [{
            'name': 'get_overview', 'description': 'Monthly overview.',
            'input_schema': {'type': 'object', 'properties': {},
                             'additionalProperties': False}}])

    def test_a_reasoning_effort_uses_the_output_config_field(self):
        call, _ = self.send(self.kit.request(reasoning_effort='xhigh'))
        self.assertEqual(call['data']['output_config'], {'effort': 'xhigh'})

    def test_an_effort_this_provider_does_not_have_is_refused_locally(self):
        for effort in ('none', 'minimal'):
            with self.subTest(effort=effort):
                transport = FakeTransport(stream_response(self.kit.plain_text()))
                adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
                with self.assertRaises(AdapterError) as refusal:
                    list(adapter.turn(self.kit.request(reasoning_effort=effort),
                                      CancellationToken()))
                self.assertEqual(refusal.exception.code, 'invalid_reasoning_effort')
                self.assertEqual(transport.calls, [])

    def test_temperature_is_refused_because_the_api_version_rejects_it(self):
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(self.kit.request(temperature=0.5), CancellationToken()))
        self.assertEqual(refusal.exception.code, 'request_rejected')
        self.assertEqual(transport.calls, [])
        self.assertFalse(adapter.capabilities().temperature)

    def test_a_key_with_a_forbidden_shape_never_opens_a_call(self):
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = anthropic.AnthropicAdapter(api_key='', transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(self.kit.request(), CancellationToken()))
        self.assertEqual(refusal.exception.code, 'unauthorized')
        self.assertEqual(transport.calls, [])


class AnthropicContinuationTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = AnthropicKit()

    def test_a_tool_batch_keeps_the_thinking_block_unchanged(self):
        transport = FakeTransport(stream_response(self.kit.tool_batch()))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        events = list(adapter.turn(self.kit.request(tools=TOOLS), CancellationToken()))
        batch = next(event for event in events if isinstance(event, ToolBatch))
        self.assertEqual(events[-1], FinalEvent('tool_calls'))
        self.assertEqual(batch.calls[0].name, 'get_overview')
        self.assertEqual(json.loads(batch.calls[0].arguments), {'month': '2026-11'})
        blocks = json.loads(batch.continuation.payload)
        self.assertEqual(blocks[0], {'type': 'thinking', 'thinking': 'Check the month.',
                                     'signature': 'synthetic-signature'})
        self.assertEqual(blocks[1], {'type': 'tool_use', 'id': self.kit.call_id,
                                     'name': 'get_overview', 'input': {'month': '2026-11'}})

    def test_the_next_round_repeats_the_assistant_blocks_and_the_results(self):
        blocks = [{'type': 'thinking', 'thinking': 'Check.', 'signature': 'sig'},
                  {'type': 'tool_use', 'id': 'toolu_0001', 'name': 'get_overview', 'input': {}}]
        request = self.kit.request(
            tools=TOOLS,
            continuation=Continuation(provider='anthropic', payload=json.dumps(blocks)),
            tool_results=(ToolResult(call_id='toolu_0001', name='get_overview',
                                     content='{"left": "100.00"}'),))
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        list(adapter.turn(request, CancellationToken()))
        messages = transport.last['data']['messages']
        self.assertEqual(messages[1], {'role': 'assistant', 'content': blocks})
        self.assertEqual(messages[2], {'role': 'user', 'content': [{
            'type': 'tool_result', 'tool_use_id': 'toolu_0001',
            'content': '{"left": "100.00"}'}]})

    def test_a_continuation_of_another_provider_is_refused(self):
        request = self.kit.request(
            tools=TOOLS, continuation=Continuation(provider='openai', payload='[]'))
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(request, CancellationToken()))
        self.assertEqual(refusal.exception.code, 'request_rejected')

    def test_a_redacted_thinking_block_returns_unchanged(self):
        payload = sse(self.kit._start(),
                      {'type': 'content_block_start', 'index': 0, 'content_block': {
                          'type': 'redacted_thinking', 'data': 'opaque-state'}},
                      {'type': 'content_block_stop', 'index': 0},
                      *self.kit._tool_use_block(1, 'toolu_0002'),
                      *self.kit._end('tool_use'))
        transport = FakeTransport(stream_response(payload))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        events = list(adapter.turn(self.kit.request(tools=TOOLS), CancellationToken()))
        batch = next(event for event in events if isinstance(event, ToolBatch))
        self.assertEqual(json.loads(batch.continuation.payload)[0],
                         {'type': 'redacted_thinking', 'data': 'opaque-state'})


class AnthropicStreamTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = AnthropicKit()

    def events(self, payload, *, tools=()):
        transport = FakeTransport(stream_response(payload))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        return list(adapter.turn(self.kit.request(tools=tools), CancellationToken()))

    def expect(self, payload, code, *, tools=()):
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload, tools=tools)
        self.assertEqual(refusal.exception.code, code)

    def test_the_cumulative_usage_of_the_last_delta_wins(self):
        events = self.events(self.kit.plain_text())
        self.assertEqual(events[-2], UsageEvent(input_tokens=31, output_tokens=7))

    def test_each_stop_reason_has_its_final_event(self):
        for reason, expected in (('end_turn', 'completed'), ('stop_sequence', 'completed'),
                                 ('max_tokens', 'max_tokens'), ('refusal', 'refusal')):
            with self.subTest(reason=reason):
                payload = sse(self.kit._start(), *self.kit._end(reason))
                self.assertEqual(self.events(payload)[-1], FinalEvent(expected))

    def test_a_paused_turn_has_no_usable_result(self):
        self.expect(sse(self.kit._start(), *self.kit._end('pause_turn')), 'incomplete')

    def test_a_tool_stop_reason_without_a_call_is_an_invalid_response(self):
        self.expect(sse(self.kit._start(), *self.kit._end('tool_use')), 'invalid_response')

    def test_a_call_without_the_tool_stop_reason_is_an_invalid_response(self):
        payload = sse(self.kit._start(), *self.kit._tool_use_block(0, 'toolu_0003'),
                      *self.kit._end('end_turn'))
        self.expect(payload, 'invalid_response', tools=TOOLS)

    def test_a_thinking_block_without_a_signature_is_an_invalid_response(self):
        payload = sse(self.kit._start(),
                      {'type': 'content_block_start', 'index': 0, 'content_block': {
                          'type': 'thinking', 'thinking': '', 'signature': ''}},
                      {'type': 'content_block_delta', 'index': 0, 'delta': {
                          'type': 'thinking_delta', 'thinking': 'Check.'}},
                      {'type': 'content_block_stop', 'index': 0},
                      *self.kit._end())
        self.expect(payload, 'invalid_response')

    def test_an_open_block_at_the_end_is_an_invalid_response(self):
        payload = sse(self.kit._start(),
                      {'type': 'content_block_start', 'index': 0,
                       'content_block': {'type': 'text', 'text': ''}},
                      *self.kit._end())
        self.expect(payload, 'invalid_response')

    def test_a_delta_without_its_block_is_an_invalid_response(self):
        payload = sse(self.kit._start(),
                      {'type': 'content_block_delta', 'index': 3,
                       'delta': {'type': 'text_delta', 'text': 'x'}})
        self.expect(payload, 'invalid_response')

    def test_an_error_event_keeps_only_its_machine_type(self):
        for kind, code in (('overloaded_error', 'unavailable'),
                           ('rate_limit_error', 'rate_limited'),
                           ('authentication_error', 'unauthorized'),
                           ('invalid_request_error', 'request_rejected')):
            with self.subTest(kind=kind):
                payload = sse(self.kit._start(), {'type': 'error', 'error': {
                    'type': kind, 'message': 'private detail'}})
                self.expect(payload, code)

    def test_oversized_tool_arguments_exceed_their_limit(self):
        payload = sse(self.kit._start(),
                      {'type': 'content_block_start', 'index': 0, 'content_block': {
                          'type': 'tool_use', 'id': 'toolu_0004', 'name': 'get_overview',
                          'input': {}}},
                      {'type': 'content_block_delta', 'index': 0, 'delta': {
                          'type': 'input_json_delta', 'partial_json': 'x' * 20000}})
        self.expect(payload, 'limit_exceeded', tools=TOOLS)

    def test_a_rejected_request_takes_its_code_from_the_body(self):
        transport = FakeTransport(json_response(
            {'type': 'error', 'error': {'type': 'not_found_error', 'message': API_KEY}},
            status=400))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(self.kit.request(), CancellationToken()))
        self.assertEqual(refusal.exception.code, 'invalid_model')


class AnthropicModelsTests(QuietTransportLogs, SimpleTestCase):
    def test_the_catalogue_reads_the_effort_capability_and_skips_retired_models(self):
        transport = FakeTransport(json_response(AnthropicKit().models_body()))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        models = adapter.list_models()
        self.assertEqual([model.slug for model in models], ['synthetic-model'])
        self.assertEqual(models[0].label, 'Synthetic model')
        self.assertEqual(models[0].reasoning_efforts, ('low', 'medium', 'high'))
        self.assertEqual(transport.last['url'], anthropic.MODELS_ENDPOINT)

    def test_a_model_without_a_capability_block_advertises_no_effort(self):
        transport = FakeTransport(json_response({'data': [
            {'id': 'plain-model', 'display_name': 'Plain', 'lifecycle': 'active'}]}))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        self.assertEqual(adapter.list_models()[0].reasoning_efforts, ())


class AnthropicCredentialTests(SimpleTestCase):
    def test_a_failure_logs_fixed_values_only(self):
        transport = FakeTransport(json_response(
            {'type': 'error', 'error': {'type': 'authentication_error', 'message': API_KEY}},
            status=401))
        adapter = anthropic.AnthropicAdapter(api_key=API_KEY, transport=transport)
        with self.assertLogs(TRANSPORT_LOGGER, level='WARNING') as records:
            with self.assertRaises(AdapterError):
                list(adapter.turn(AnthropicKit().request(), CancellationToken()))
        for line in records.output:
            self.assertNotIn(API_KEY, line)
            self.assertNotIn('x-api-key:', line)
