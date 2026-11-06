# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The compatible-endpoint adapter: allowlisted base URL, tool deltas, probe."""
import json

from django.test import SimpleTestCase

from assistant.providers import compatible
from assistant.providers import transport as http
from assistant.providers.base import (
    AdapterError, CancellationToken, Continuation, FinalEvent, ToolBatch, ToolResult, UsageEvent,
)
from assistant.tests.support_providers import (
    API_KEY, COMPATIBLE_BASE, TOOLS, TRANSPORT_LOGGER, CompatibleKit, FakeTransport,
    QuietTransportLogs, json_response, sse, stream_response,
)


class CompatibleRequestTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = CompatibleKit()

    def adapter(self, transport, *, api_key=API_KEY):
        return compatible.CompatibleAdapter(base_url=COMPATIBLE_BASE, api_key=api_key,
                                            transport=transport)

    def send(self, request, payload=None, *, api_key=API_KEY):
        transport = FakeTransport(stream_response(payload or self.kit.plain_text()))
        list(self.adapter(transport, api_key=api_key).turn(request, CancellationToken()))
        return transport.last

    def test_the_adapter_adds_only_the_documented_paths(self):
        adapter = self.adapter(FakeTransport())
        self.assertEqual(adapter.completions_endpoint, COMPATIBLE_BASE + '/chat/completions')
        self.assertEqual(adapter.models_endpoint, COMPATIBLE_BASE + '/models')

    def test_a_base_url_that_cannot_be_normalized_is_refused(self):
        for base in ('', 'ftp://host/v1', 'http://host/v1?key=1'):
            with self.subTest(base=base):
                with self.assertRaises(AdapterError) as refusal:
                    compatible.CompatibleAdapter(base_url=base, transport=FakeTransport())
                self.assertEqual(refusal.exception.code, 'endpoint_not_allowed')

    def test_every_call_names_its_allowlist_entry_and_the_longer_bound(self):
        call = self.send(self.kit.request())
        self.assertEqual(call['allowed_base'], COMPATIBLE_BASE)
        self.assertEqual(call['total_timeout'], http.COMPATIBLE_TOTAL_TIMEOUT)
        self.assertEqual(call['total_timeout'], 300)

    def test_the_body_asks_for_the_usage_chunk(self):
        call = self.send(self.kit.request())
        self.assertEqual(call['data']['stream_options'], {'include_usage': True})
        self.assertEqual(call['data']['max_tokens'], 1024)
        self.assertEqual(call['data']['messages'], [
            {'role': 'system', 'content': 'You are Tuxedo, the financial assistant.'},
            {'role': 'user', 'content': 'How much is left to spend?'}])

    def test_the_key_is_optional(self):
        call = self.send(self.kit.request(), api_key='')
        self.assertNotIn('Authorization', call['headers'])
        call = self.send(self.kit.request())
        self.assertEqual(call['headers']['Authorization'], 'Bearer ' + API_KEY)

    def test_a_tool_schema_is_nested_under_function(self):
        call = self.send(self.kit.request(tools=TOOLS))
        self.assertEqual(call['data']['tools'], [{'type': 'function', 'function': {
            'name': 'get_overview', 'description': 'Monthly overview.', 'strict': True,
            'parameters': {'type': 'object', 'properties': {},
                           'additionalProperties': False}}}])

    def test_the_effort_uses_the_chat_field_name(self):
        call = self.send(self.kit.request(reasoning_effort='low', temperature=0.2))
        self.assertEqual(call['data']['reasoning_effort'], 'low')
        self.assertEqual(call['data']['temperature'], 0.2)

    def test_a_key_with_a_forbidden_shape_never_opens_a_call(self):
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        adapter = self.adapter(transport, api_key='with space')
        with self.assertRaises(AdapterError) as refusal:
            list(adapter.turn(self.kit.request(), CancellationToken()))
        self.assertEqual(refusal.exception.code, 'unauthorized')
        self.assertEqual(transport.calls, [])


class CompatibleToolTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = CompatibleKit()

    def adapter(self, transport):
        return compatible.CompatibleAdapter(base_url=COMPATIBLE_BASE, api_key=API_KEY,
                                            transport=transport)

    def events(self, payload, *, tools=TOOLS):
        transport = FakeTransport(stream_response(payload))
        return list(self.adapter(transport).turn(self.kit.request(tools=tools),
                                                 CancellationToken()))

    def test_the_fragments_of_one_call_are_joined_by_index(self):
        events = self.events(self.kit.tool_batch())
        batch = next(event for event in events if isinstance(event, ToolBatch))
        self.assertEqual(events[-1], FinalEvent('tool_calls'))
        self.assertEqual(batch.calls[0].id, self.kit.call_id)
        self.assertEqual(json.loads(batch.calls[0].arguments), {'month': '2026-11'})

    def test_two_calls_keep_their_own_index(self):
        payload = sse(
            self.kit._chunk({'tool_calls': [
                {'index': 0, 'id': 'call_a', 'function': {'name': 'get_overview',
                                                          'arguments': '{"month"'}},
                {'index': 1, 'id': 'call_b', 'function': {'name': 'get_overview',
                                                          'arguments': '{"mon'}}]}),
            self.kit._chunk({'tool_calls': [
                {'index': 1, 'function': {'arguments': 'th": "2026-12"}'}},
                {'index': 0, 'function': {'arguments': ': "2026-11"}'}}]}),
            self.kit._chunk({}, 'tool_calls')) + b'data: [DONE]\n\n'
        batch = next(event for event in self.events(payload) if isinstance(event, ToolBatch))
        self.assertEqual([call.id for call in batch.calls], ['call_a', 'call_b'])
        self.assertEqual([json.loads(call.arguments)['month'] for call in batch.calls],
                         ['2026-11', '2026-12'])

    def test_a_changed_identifier_on_one_index_is_an_invalid_response(self):
        payload = sse(
            self.kit._chunk({'tool_calls': [{'index': 0, 'id': 'call_a',
                                             'function': {'name': 'get_overview'}}]}),
            self.kit._chunk({'tool_calls': [{'index': 0, 'id': 'call_b'}]}))
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_an_announced_call_that_never_arrives_is_an_invalid_response(self):
        payload = sse(self.kit._chunk({}, 'tool_calls')) + b'data: [DONE]\n\n'
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_the_continuation_is_a_plain_assistant_message(self):
        batch = next(event for event in self.events(self.kit.tool_batch())
                     if isinstance(event, ToolBatch))
        message = json.loads(batch.continuation.payload)
        self.assertEqual(message['role'], 'assistant')
        self.assertEqual(message['tool_calls'][0]['function']['name'], 'get_overview')

    def test_the_next_round_appends_the_assistant_message_and_the_tool_messages(self):
        message = {'role': 'assistant', 'content': None, 'tool_calls': [
            {'id': 'call_abc', 'type': 'function',
             'function': {'name': 'get_overview', 'arguments': '{}'}}]}
        request = self.kit.request(
            tools=TOOLS,
            continuation=Continuation(provider='compatible', payload=json.dumps(message)),
            tool_results=(ToolResult(call_id='call_abc', name='get_overview',
                                     content='{"left": "100.00"}'),))
        transport = FakeTransport(stream_response(self.kit.plain_text()))
        list(self.adapter(transport).turn(request, CancellationToken()))
        messages = transport.last['data']['messages']
        self.assertEqual(messages[2], message)
        self.assertEqual(messages[3], {'role': 'tool', 'tool_call_id': 'call_abc',
                                       'content': '{"left": "100.00"}'})

    def test_a_refused_request_with_tools_reports_missing_tool_support(self):
        for status in (400, 404, 422, 501):
            with self.subTest(status=status):
                transport = FakeTransport(json_response({'error': {'message': 'no tools'}},
                                                        status=status))
                with self.assertRaises(AdapterError) as refusal:
                    list(self.adapter(transport).turn(self.kit.request(tools=TOOLS),
                                                      CancellationToken()))
                self.assertEqual(refusal.exception.code, 'tools_unsupported')

    def test_the_same_status_without_tools_stays_a_rejected_request(self):
        transport = FakeTransport(json_response({'error': {'message': 'bad'}}, status=400))
        with self.assertRaises(AdapterError) as refusal:
            list(self.adapter(transport).turn(self.kit.request(), CancellationToken()))
        self.assertEqual(refusal.exception.code, 'request_rejected')

    def test_the_probe_answers_whether_the_endpoint_accepts_tools(self):
        transport = FakeTransport(json_response({'choices': []}))
        self.assertIs(self.adapter(transport).probe_tools('synthetic-model'), True)
        self.assertEqual(transport.last['data']['tools'], [compatible.PROBE_TOOL])
        self.assertEqual(transport.last['data']['max_tokens'], 1)
        self.assertFalse(transport.last['stream'])

        transport = FakeTransport(json_response({'error': {'message': 'tools'}}, status=400))
        self.assertIs(self.adapter(transport).probe_tools('synthetic-model'), False)

    def test_the_probe_reports_another_failure_as_an_error(self):
        transport = FakeTransport(json_response({'error': {}}, status=401))
        with self.assertRaises(AdapterError) as refusal:
            self.adapter(transport).probe_tools('synthetic-model')
        self.assertEqual(refusal.exception.code, 'unauthorized')


class CompatibleStreamTests(QuietTransportLogs, SimpleTestCase):
    def setUp(self):
        super().setUp()
        self.kit = CompatibleKit()

    def events(self, payload, *, tools=()):
        transport = FakeTransport(stream_response(payload))
        adapter = compatible.CompatibleAdapter(base_url=COMPATIBLE_BASE, api_key=API_KEY,
                                               transport=transport)
        return list(adapter.turn(self.kit.request(tools=tools), CancellationToken()))

    def test_the_usage_chunk_becomes_a_usage_event(self):
        events = self.events(self.kit.plain_text())
        self.assertEqual(events[-2], UsageEvent(input_tokens=31, output_tokens=7))

    def test_each_finish_reason_has_its_final_event(self):
        for reason, expected in (('stop', 'completed'), ('length', 'max_tokens'),
                                 ('content_filter', 'refusal')):
            with self.subTest(reason=reason):
                payload = sse(self.kit._chunk({}, reason)) + b'data: [DONE]\n\n'
                self.assertEqual(self.events(payload)[-1], FinalEvent(expected))

    def test_an_unknown_finish_reason_is_an_invalid_response(self):
        payload = sse(self.kit._chunk({}, 'exploded')) + b'data: [DONE]\n\n'
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_a_second_choice_is_an_invalid_response(self):
        payload = sse({'object': 'chat.completion.chunk', 'choices': [
            {'index': 0, 'delta': {'content': 'a'}},
            {'index': 1, 'delta': {'content': 'b'}}]})
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'invalid_response')

    def test_an_error_object_inside_the_stream_keeps_its_machine_code(self):
        payload = sse({'error': {'code': 'rate_limit_exceeded', 'message': 'private detail'}})
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'rate_limited')

    def test_a_stream_without_the_sentinel_is_an_interruption(self):
        payload = sse(self.kit._chunk({'content': 'Left'}), self.kit._chunk({}, 'stop'))
        with self.assertRaises(AdapterError) as refusal:
            self.events(payload)
        self.assertEqual(refusal.exception.code, 'interrupted')


class CompatibleModelsTests(QuietTransportLogs, SimpleTestCase):
    def test_the_catalogue_reads_the_list_body(self):
        transport = FakeTransport(json_response(CompatibleKit().models_body()))
        adapter = compatible.CompatibleAdapter(base_url=COMPATIBLE_BASE, transport=transport)
        self.assertEqual([model.slug for model in adapter.list_models()], ['synthetic-model'])
        self.assertEqual(transport.last['url'], COMPATIBLE_BASE + '/models')
        self.assertEqual(transport.last['allowed_base'], COMPATIBLE_BASE)


class CompatibleCredentialTests(SimpleTestCase):
    def test_a_failure_logs_fixed_values_only(self):
        transport = FakeTransport(json_response({'error': {'message': API_KEY}}, status=401))
        adapter = compatible.CompatibleAdapter(base_url=COMPATIBLE_BASE, api_key=API_KEY,
                                               transport=transport)
        with self.assertLogs(TRANSPORT_LOGGER, level='WARNING') as records:
            with self.assertRaises(AdapterError):
                list(adapter.turn(CompatibleKit().request(), CancellationToken()))
        for line in records.output:
            self.assertNotIn(API_KEY, line)
            self.assertNotIn('Bearer', line)
