# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The provider registry: operator control over providers and endpoints."""
from django.test import SimpleTestCase, override_settings

from assistant.providers import (
    ProviderNotAllowed, allowed_endpoints, available_providers, get_adapter,
)
from assistant.providers.anthropic import AnthropicAdapter
from assistant.providers.compatible import CompatibleAdapter
from assistant.providers.base import (
    CancellationToken, ErrorEvent, FinalEvent, TextDelta, ToolBatch, UsageEvent, stream_turn,
)
from assistant.providers.openai import OpenAIAdapter
from assistant.providers.synthetic import SyntheticAdapter, error_turn, text_turn, tool_turn
from assistant.tests.support_providers import (
    API_KEY, COMPATIBLE_BASE, QuietTransportLogs, make_request,
)

ENDPOINTS = (COMPATIBLE_BASE, 'https://models.example.com/v1')


class AvailableProvidersTests(SimpleTestCase):
    @override_settings(ASSISTANT_PROVIDERS=('anthropic', 'openai', 'compatible'),
                       ASSISTANT_COMPATIBLE_ENDPOINTS=ENDPOINTS)
    def test_order_follows_the_known_providers_not_the_environment(self):
        self.assertEqual(available_providers(), ('openai', 'anthropic', 'compatible'))

    @override_settings(ASSISTANT_PROVIDERS=('openai',), ASSISTANT_COMPATIBLE_ENDPOINTS=ENDPOINTS)
    def test_only_the_allowed_providers_appear(self):
        self.assertEqual(available_providers(), ('openai',))

    @override_settings(ASSISTANT_PROVIDERS=('openai', 'compatible'),
                       ASSISTANT_COMPATIBLE_ENDPOINTS=())
    def test_compatible_needs_an_allowlisted_endpoint(self):
        self.assertEqual(available_providers(), ('openai',))

    @override_settings(ASSISTANT_COMPATIBLE_ENDPOINTS=(
        'https://models.example.com/v1/', 'https://MODELS.example.com/v1', ' ', 'ftp://x/v1'))
    def test_endpoints_are_normalized_and_deduplicated(self):
        self.assertEqual(allowed_endpoints(), ('https://models.example.com/v1',))


@override_settings(ASSISTANT_PROVIDERS=('openai', 'anthropic', 'compatible'),
                   ASSISTANT_COMPATIBLE_ENDPOINTS=ENDPOINTS)
class GetAdapterTests(QuietTransportLogs, SimpleTestCase):
    def test_each_allowed_provider_returns_its_adapter(self):
        self.assertIsInstance(get_adapter('openai', api_key=API_KEY), OpenAIAdapter)
        self.assertIsInstance(get_adapter('anthropic', api_key=API_KEY), AnthropicAdapter)
        adapter = get_adapter('compatible', base_url=COMPATIBLE_BASE + '/')
        self.assertIsInstance(adapter, CompatibleAdapter)
        self.assertEqual(adapter.base_url, COMPATIBLE_BASE)
        self.assertEqual(adapter.completions_endpoint, COMPATIBLE_BASE + '/chat/completions')

    def test_a_provider_outside_the_operator_list_is_refused(self):
        with override_settings(ASSISTANT_PROVIDERS=('openai',)):
            for provider in ('anthropic', 'compatible', 'synthetic', '', None, 'OpenAI'):
                with self.subTest(provider=provider):
                    with self.assertRaises(ProviderNotAllowed):
                        get_adapter(provider, api_key=API_KEY)

    def test_a_base_url_outside_the_allowlist_is_refused(self):
        for base in ('https://other.example.com/v1', 'http://127.0.0.1:11434', '',
                     COMPATIBLE_BASE + '/chat/completions', 'file:///etc/passwd'):
            with self.subTest(base=base):
                with self.assertRaises(ProviderNotAllowed):
                    get_adapter('compatible', base_url=base)

    def test_a_fixed_endpoint_provider_refuses_a_base_url(self):
        for provider in ('openai', 'anthropic'):
            with self.subTest(provider=provider):
                with self.assertRaises(ProviderNotAllowed):
                    get_adapter(provider, api_key=API_KEY, base_url='https://proxy.example.com')

    def test_a_refusal_never_shows_the_key(self):
        with self.assertRaises(ProviderNotAllowed) as refusal:
            get_adapter('compatible', api_key=API_KEY, base_url='https://other.example.com')
        self.assertNotIn(API_KEY, str(refusal.exception) + repr(refusal.exception))

    def test_the_adapter_representation_holds_no_key(self):
        for adapter in (get_adapter('openai', api_key=API_KEY),
                        get_adapter('anthropic', api_key=API_KEY),
                        get_adapter('compatible', api_key=API_KEY, base_url=COMPATIBLE_BASE)):
            with self.subTest(adapter=type(adapter).__name__):
                self.assertNotIn(API_KEY, repr(adapter))

    def test_an_injected_transport_reaches_the_adapter(self):
        marker = object()
        self.assertIs(get_adapter('openai', api_key=API_KEY, transport=marker).transport, marker)
        self.assertIs(get_adapter('compatible', base_url=COMPATIBLE_BASE,
                                  transport=marker).transport, marker)


class SyntheticAdapterTests(SimpleTestCase):
    """The scripted adapter that other packages and browser tests use."""

    def events(self, adapter, cancellation=None, request=None):
        return list(stream_turn(adapter, request or make_request(),
                                cancellation or CancellationToken()))

    def test_a_text_turn_ends_with_its_final_event(self):
        adapter = SyntheticAdapter([text_turn('Left to spend: ', '100.00.')])
        events = self.events(adapter)
        self.assertEqual(''.join(event.text for event in events
                                 if isinstance(event, TextDelta)), 'Left to spend: 100.00.')
        self.assertEqual(events[-2], UsageEvent(input_tokens=12, output_tokens=8))
        self.assertEqual(events[-1], FinalEvent('completed'))
        self.assertEqual(len(adapter.requests), 1)

    def test_a_tool_turn_sends_one_batch_and_its_final_event(self):
        adapter = SyntheticAdapter([tool_turn([('call-1', 'get_overview', '{"month": "2026-11"}')])])
        events = self.events(adapter)
        batch = next(event for event in events if isinstance(event, ToolBatch))
        self.assertEqual(batch.calls[0].name, 'get_overview')
        self.assertEqual(batch.continuation.provider, 'synthetic')
        self.assertEqual(events[-1], FinalEvent('tool_calls'))

    def test_an_error_turn_becomes_a_normalized_error_event(self):
        adapter = SyntheticAdapter([error_turn('rate_limited')])
        self.assertEqual(self.events(adapter)[-1], ErrorEvent('rate_limited'))

    def test_the_script_plays_one_item_for_each_turn(self):
        adapter = SyntheticAdapter([text_turn('First.'), text_turn('Second.')])
        self.assertEqual(self.events(adapter)[0], TextDelta('First.'))
        self.assertEqual(self.events(adapter)[0], TextDelta('Second.'))
        self.assertEqual(adapter.played, 2)

    def test_an_exhausted_script_plays_the_default_turn(self):
        adapter = SyntheticAdapter([])
        self.assertEqual(self.events(adapter)[0], TextDelta('Synthetic reply.'))

    def test_an_item_can_read_the_request(self):
        adapter = SyntheticAdapter([lambda request: text_turn(request.model)])
        self.assertEqual(self.events(adapter)[0], TextDelta('synthetic-model'))

    def test_a_cancelled_turn_stops_at_its_next_event(self):
        adapter = SyntheticAdapter([text_turn('First.', 'Second.')])
        cancellation = CancellationToken()
        events = []
        for event in stream_turn(adapter, make_request(), cancellation):
            events.append(event)
            cancellation.cancel()
        self.assertEqual(events, [TextDelta('First.'), ErrorEvent('cancelled')])

    def test_the_capabilities_and_models_are_typed(self):
        adapter = SyntheticAdapter()
        self.assertTrue(adapter.capabilities().tools)
        self.assertEqual(adapter.list_models()[0].slug, 'synthetic-model')

    @override_settings(ASSISTANT_PROVIDERS=('openai', 'anthropic', 'compatible'),
                       ASSISTANT_COMPATIBLE_ENDPOINTS=ENDPOINTS)
    def test_the_registry_never_returns_the_synthetic_adapter(self):
        self.assertNotIn('synthetic', available_providers())
        with self.assertRaises(ProviderNotAllowed):
            get_adapter('synthetic')
