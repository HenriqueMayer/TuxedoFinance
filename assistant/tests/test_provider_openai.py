# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The OpenAI Responses adapter: request body, continuation and failures."""
import json

from django.test import SimpleTestCase

from assistant.providers import openai
from assistant.providers.base import (
    MAX_TOOL_BYTES, AdapterError, CancellationToken, Continuation, FinalEvent, ToolBatch,
    ToolResult, UsageEvent,
)
from assistant.tests.support_providers import (
    API_KEY, TOOLS, TRANSPORT_LOGGER, FakeTransport, OpenAIKit, QuietTransportLogs,
    json_response, sse, stream_response,
)


class OpenAIRequestTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = OpenAIKit()

    def send(self, request, payload=None):
        transport = FakeTransport(stream_response(payload or self.kit.plain_text()))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        events = list(adapter.turn(request, CancellationToken()))
        return transport.last, events

    def test_the_body_keeps_no_copy_on_the_provider(self):
        call, _ = self.send(self.kit.request())
        self.assertEqual(call['method'], 'POST')
        self.assertEqual(call['url'], openai.RESPONSES_ENDPOINT)
        self.assertIs(call['data']['store'], False)
        self.assertIs(call['data']['stream'], True)
        self.assertEqual(call['data']['max_output_tokens'], 1024)
        self.assertEqual(call['data']['instructions'],
                         'You are Tuxedo, the financial assistant.')
        self.assertEqual(call['data']['input'],
                         [{'role': 'user', 'content': 'How much is left to spend?'}])
        self.assertNotIn('tools', call['data'])
        self.assertNotIn('reasoning', call['data'])
        self.assertNotIn('temperature', call['data'])

    def test_the_headers_carry_the_bearer_key_and_ask_for_events(self):
        call, _ = self.send(self.kit.request())
        self.assertEqual(call['headers']['Authorization'], 'Bearer ' + API_KEY)
        self.assertEqual(call['headers']['Accept'], 'text/event-stream')
        self.assertEqual(call['headers']['Content-Type'], 'application/json')
        self.assertIsNone(call['allowed_base'])

    def test_a_tool_schema_becomes_a_function_tool(self):
        call, _ = self.send(self.kit.request(tools=TOOLS))
        self.assertEqual(call['data']['tools'], [{
            'type': 'function', 'name': 'get_overview',
            'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False},
            'description': 'Monthly overview.', 'strict': True}])
        self.assertEqual(call['data']['include'], ['reasoning.encrypted_content'])

    def test_an_empty_effort_sends_no_reasoning_field(self):
        call, _ = self.send(self.kit.request(reasoning_effort='high', temperature=0.5))
        self.assertEqual(call['data']['reasoning'], {'effort': 'high'})
        self.assertEqual(call['data']['temperature'], 0.5)

    def test_a_turn_without_a_valid_model_never_opens_a_call(self):
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        request = self.kit.request()
        object.__setattr__(request, 'model', 'not a model')
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(request, CancellationToken()))
        self.assertEqual(refusal.exception.code, 'invalid_model')
        self.assertEqual(transport.calls, [])

    def test_a_key_with_a_forbidden_shape_never_opens_a_call(self):
        for key in ('', 'with space', 'line\nbreak', 'x' * 20000, None):
            with self.subTest(key=key):
                transport = FakeTransport(stream_response(self.kit.plain_text()))
                adapter = openai.OpenAIAdapter(api_key=key, transport=transport)
                with self.assertRaises(AdapterError) as refusal:
                    list(adapter.turn(self.kit.request(), CancellationToken()))
                self.assertEqual(refusal.exception.code, 'unauthorized')
                self.assertEqual(transport.calls, [])

    def test_a_base_url_is_refused_because_the_endpoints_are_fixed(self):
        with self.assertRaises(AdapterError) as refusal:
            openai.OpenAIAdapter(api_key=API_KEY, base_url='https://proxy.example.com')
        self.assertEqual(refusal.exception.code, 'endpoint_not_allowed')


class OpenAIContinuationTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = OpenAIKit()

    def test_a_tool_batch_returns_the_output_items_as_its_continuation(self):
        transport = FakeTransport(stream_response(self.kit.tool_batch()))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        events = list(adapter.turn(self.kit.request(tools=TOOLS), CancellationToken()))
        batch = next(event for event in events if isinstance(event, ToolBatch))
        self.assertEqual(events[-1], FinalEvent('tool_calls'))
        self.assertEqual(batch.continuation.provider, 'openai')
        items = json.loads(batch.continuation.payload)
        self.assertEqual(items[0]['call_id'], self.kit.call_id)
        self.assertEqual(items[0]['type'], 'function_call')

    def test_the_next_round_repeats_the_items_and_appends_the_results(self):
        state = json.dumps([
            {'type': 'reasoning', 'id': 'rs_1', 'encrypted_content': 'opaque', 'summary': []},
            {'type': 'function_call', 'call_id': 'call-0001', 'name': 'get_overview',
             'arguments': '{}', 'status': 'completed'}])
        request = self.kit.request(
            tools=TOOLS,
            continuation=Continuation(provider='openai', payload=state),
            tool_results=(ToolResult(call_id='call-0001', name='get_overview',
                                     content='{"left": "100.00"}'),))
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        list(adapter.turn(request, CancellationToken()))
        sent = transport.last['data']['input']
        self.assertEqual(sent[0]['role'], 'user')
        self.assertEqual(sent[1]['encrypted_content'], 'opaque')
        self.assertEqual(sent[2]['type'], 'function_call')
        self.assertEqual(sent[3], {'type': 'function_call_output', 'call_id': 'call-0001',
                                   'output': '{"left": "100.00"}'})

    def test_a_continuation_of_another_provider_is_refused(self):
        request = self.kit.request(
            tools=TOOLS,
            continuation=Continuation(provider='anthropic', payload='[]'),
            tool_results=())
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(request, CancellationToken()))
        self.assertEqual(refusal.exception.code, 'request_rejected')
        self.assertEqual(transport.calls, [])


class OpenAIStreamTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = OpenAIKit()

    def events(self, payload, *, tools=()):
        transport = FakeTransport(stream_response(payload))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        return list(adapter.turn(self.kit.request(tools=tools), CancellationToken()))

    def expect(self, payload, code, *, tools=()):
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload, tools=tools)
        self.assertEqual(refusal.exception.code, code)

    def test_usage_arrives_before_the_terminal_event(self):
        events = self.events(self.kit.plain_text())
        self.assertEqual(events[-2], UsageEvent(input_tokens=31, output_tokens=7))
        self.assertEqual(events[-1], FinalEvent('completed'))

    def test_a_truncated_turn_reports_the_token_limit(self):
        payload = sse({'type': 'response.incomplete', 'response': {
            'status': 'incomplete', 'incomplete_details': {'reason': 'max_output_tokens'},
            'usage': {'input_tokens': 31, 'output_tokens': 7}}})
        self.assertEqual(self.events(payload)[-1], FinalEvent('max_tokens'))

    def test_another_incomplete_reason_is_not_a_result(self):
        payload = sse({'type': 'response.incomplete', 'response': {
            'status': 'incomplete', 'incomplete_details': {'reason': 'content_filter'}}})
        self.expect(payload, 'incomplete')

    def test_a_refusal_ends_the_turn_with_its_stop_reason(self):
        payload = sse({'type': 'response.completed', 'response': {
            'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
                                               'content': [{'type': 'refusal',
                                                            'refusal': 'No.'}]}]}})
        self.assertEqual(self.events(payload)[-1], FinalEvent('refusal'))

    def test_a_failed_response_keeps_only_its_machine_code(self):
        payload = sse({'type': 'response.failed', 'response': {
            'error': {'code': 'model_not_found', 'message': 'private detail'}}})
        self.expect(payload, 'invalid_model')

    def test_a_rejected_reasoning_effort_has_its_own_code(self):
        transport = FakeTransport(json_response(
            {'error': {'code': 'unsupported_value', 'param': 'reasoning.effort'}}, status=400))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(self.kit.request(reasoning_effort='max'), CancellationToken()))
        self.assertEqual(refusal.exception.code, 'invalid_reasoning_effort')

    def test_a_completed_snapshot_must_agree_with_the_closed_items(self):
        item = {'type': 'function_call', 'call_id': 'call-0001', 'name': 'get_overview',
                'arguments': '{"month": "2026-11"}', 'status': 'completed'}
        other = dict(item, arguments='{"month": "2026-12"}')
        payload = sse({'type': 'response.output_item.done', 'output_index': 0, 'item': item},
                      {'type': 'response.completed',
                       'response': {'status': 'completed', 'output': [other]}})
        self.expect(payload, 'invalid_response', tools=TOOLS)

    def test_an_announced_call_must_appear_in_the_final_output(self):
        payload = sse({'type': 'response.function_call_arguments.delta', 'output_index': 0,
                       'delta': '{}'},
                      {'type': 'response.completed', 'response': {
                          'status': 'completed',
                          'output': [{'type': 'message', 'role': 'assistant', 'content': []}]}})
        self.expect(payload, 'invalid_response', tools=TOOLS)

    def test_an_incomplete_output_item_is_not_executable(self):
        payload = sse({'type': 'response.output_item.done', 'output_index': 0, 'item': {
            'type': 'function_call', 'call_id': 'call-0001', 'name': 'get_overview',
            'arguments': '{}', 'status': 'in_progress'}})
        self.expect(payload, 'invalid_response', tools=TOOLS)

    def test_oversized_tool_arguments_exceed_their_limit(self):
        item = {'type': 'function_call', 'call_id': 'call-0001', 'name': 'get_overview',
                'arguments': json.dumps({'month': 'x' * (MAX_TOOL_BYTES + 100)}),
                'status': 'completed'}
        payload = sse({'type': 'response.completed',
                       'response': {'status': 'completed', 'output': [item]}})
        self.expect(payload, 'limit_exceeded', tools=TOOLS)

    def test_a_sentinel_instead_of_a_result_is_an_interruption(self):
        self.expect(b'data: [DONE]\n\n', 'interrupted')


class OpenAIModelsTests(QuietTransportLogs, SimpleTestCase):
    def test_the_catalogue_keeps_the_server_order(self):
        transport = FakeTransport(json_response(OpenAIKit().models_body()))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        models = adapter.list_models()
        self.assertEqual([model.slug for model in models], ['synthetic-model', 'other-model'])
        self.assertEqual(transport.last['url'], openai.MODELS_ENDPOINT)
        self.assertEqual(transport.last['headers']['Accept'], 'application/json')

    def test_a_catalogue_that_is_not_a_list_is_an_invalid_response(self):
        transport = FakeTransport(json_response({'data': {'id': 'x'}}))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        with self.assertRaises(AdapterError) as refusal:
            adapter.list_models()
        self.assertEqual(refusal.exception.code, 'invalid_response')


class OpenAICredentialTests(SimpleTestCase):
    """The key must not reach a log record, an exception or an event."""

    def test_a_failure_logs_fixed_values_only(self):
        transport = FakeTransport(json_response(
            {'error': {'code': 'invalid_api_key', 'message': API_KEY}}, status=401))
        adapter = openai.OpenAIAdapter(api_key=API_KEY, transport=transport)
        with self.assertLogs(TRANSPORT_LOGGER, level='WARNING') as records:
            with self.assertRaises(AdapterError):
                list(adapter.turn(OpenAIKit().request(), CancellationToken()))
        for line in records.output:
            self.assertNotIn(API_KEY, line)
            self.assertNotIn('Bearer', line)
        self.assertIn('code=unauthorized status=401', records.output[0])
