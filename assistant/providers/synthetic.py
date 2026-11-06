# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A deterministic adapter for tests. It needs no network and no credential.

The synthetic adapter plays a script: one list of typed events for each turn.
Django tests, browser tests and the chat interface use it instead of a
provider. ``get_adapter`` never returns it, because ``synthetic`` is not an
operator provider; a test replaces ``get_adapter`` or passes the adapter in.

Example:

    adapter = SyntheticAdapter([
        text_turn('Left to spend: 100.00.'),
        tool_turn([('call-1', 'get_overview', '{"month": "2026-11"}')]),
        error_turn('rate_limited'),
    ])
    events = list(stream_turn(adapter, request, CancellationToken()))

Rules:

* ``turn`` yields the events of the next script item and records the request in
  ``requests``. An exhausted script plays ``DEFAULT_TURN``, so a browser test
  never fails on one extra turn.
* An item can also be a callable that takes the request and returns events, or
  an ``AdapterError``, which is raised.
* ``delay`` waits that many seconds before each event, so a test can watch the
  reply arrive. Cancellation is checked before each event and during the wait.
"""
from dataclasses import dataclass, field
import time

from assistant.providers.base import (
    AdapterError, Capabilities, Continuation, FinalEvent, ModelInfo, TextDelta, ToolBatch,
    ToolCall, TurnRequest, UsageEvent,
)

PROVIDER = 'synthetic'
DEFAULT_MODELS = (ModelInfo(slug='synthetic-model', label='Synthetic model'),
                  ModelInfo(slug='synthetic-reasoning', label='Synthetic reasoning',
                            reasoning_efforts=('low', 'medium', 'high')))


def text_turn(*texts, input_tokens=12, output_tokens=8, stop_reason='completed'):
    """Return one turn that answers text and ends."""
    events = [TextDelta(text) for text in texts if text]
    if input_tokens or output_tokens:
        events.append(UsageEvent(input_tokens=input_tokens, output_tokens=output_tokens))
    events.append(FinalEvent(stop_reason))
    return tuple(events)


def tool_turn(calls, *, text='', payload='{"synthetic": true}', input_tokens=20,
              output_tokens=10):
    """Return one turn that asks for tool calls.

    ``calls`` is a sequence of ``(id, name, arguments)``, where ``arguments`` is
    JSON text. A tool batch is always followed by its final event, as the turn
    contract asks.
    """
    events = [TextDelta(text)] if text else []
    batch = ToolBatch(
        calls=tuple(ToolCall(id=identifier, name=name, arguments=arguments)
                    for identifier, name, arguments in calls),
        continuation=Continuation(provider=PROVIDER, payload=payload))
    if input_tokens or output_tokens:
        events.append(UsageEvent(input_tokens=input_tokens, output_tokens=output_tokens))
    events.append(batch)
    events.append(FinalEvent('tool_calls'))
    return tuple(events)


def error_turn(code='provider_error'):
    """Return one turn that fails with a normalized code."""
    return AdapterError(code)


DEFAULT_TURN = text_turn('Synthetic reply.')


@dataclass
class SyntheticAdapter:
    """An adapter that plays scripted events. ``requests`` records every turn."""

    script: tuple = ()
    models: tuple = DEFAULT_MODELS
    capability: Capabilities | None = None
    delay: float = 0.0
    requests: list = field(default_factory=list)
    played: int = 0
    provider: str = PROVIDER

    def __post_init__(self):
        self.script = tuple(self.script)

    def capabilities(self):
        return self.capability or Capabilities(
            tools=True, streaming=True, continuation=True, temperature=True,
            reasoning_efforts=('low', 'medium', 'high'))

    def list_models(self):
        return tuple(self.models)

    def turn(self, request, cancellation):
        if not isinstance(request, TurnRequest):
            raise AdapterError('invalid_response')
        self.requests.append(request)
        item = self.script[self.played] if self.played < len(self.script) else DEFAULT_TURN
        self.played += 1
        if isinstance(item, AdapterError):
            raise item
        if callable(item):
            item = item(request)
        for event in tuple(item):
            if self.delay:
                time.sleep(self.delay)
            cancellation.raise_if_cancelled()
            if isinstance(event, AdapterError):
                raise event
            yield event
