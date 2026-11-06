# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Typed turn boundary between one provider and the run orchestrator.

An adapter converts one model turn for one provider into the events below. It
owns bounded input/output timeouts, holds no persistence and runs outside
database transactions. It does not run tools, does not retry and does not
change the model or the provider. The orchestrator owns the tool loop, the
budgets, the audit records and storage (docs/v2/assistant.md).

A continuation is opaque provider state that belongs to one tool batch, for
example encrypted reasoning items or thinking blocks. Only the adapter that
produced it reads it again.
"""
from collections.abc import Iterator
from dataclasses import dataclass
import json
import re
from threading import Event, Lock
from typing import Literal, Protocol

from django.db import connections

# Normalized codes. An adapter never exposes provider text, which can contain
# credential material.
ERROR_CODES = frozenset({
    'unavailable', 'cancelled', 'provider_error', 'transport_error', 'rate_limited', 'unauthorized',
    'limit_exceeded', 'incomplete', 'interrupted', 'timeout', 'invalid_model', 'request_rejected',
    'invalid_response', 'permission_denied', 'invalid_reasoning_effort', 'endpoint_not_allowed',
    'tools_unsupported',
})

STOP_REASONS = frozenset({'completed', 'tool_calls', 'max_tokens', 'refusal'})

# Protocol vocabulary, not a per-model capability map.
REASONING_EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')

MAX_TOOL_BYTES = 16 * 1024
# The runner returns the results of the earlier rounds of a reply inside the
# first tool result of the current round, never in a user turn (finding S-2).
# That part is at most MAX_CARRY_BYTES, so one tool result holds both.
MAX_CARRY_BYTES = 48 * 1024
MAX_TOOL_RESULT_BYTES = MAX_TOOL_BYTES + MAX_CARRY_BYTES
# Opaque provider state of one tool batch, for example OpenAI encrypted
# reasoning items or Anthropic thinking blocks. It goes back in the next
# request, so it stays well below the transport request limit (512 KiB).
# Measure the real size at the first live probe (package 5.6).
MAX_CONTINUATION_BYTES = 192 * 1024
# The question and up to 19 earlier turns (docs/v2/assistant.md, privacy notice).
MAX_HISTORY_TURNS = 20
MAX_TEXT_BYTES = 64 * 1024


class AdapterError(Exception):
    """A normalized provider failure. ``code`` is always in ERROR_CODES."""

    def __init__(self, code='provider_error'):
        self.code = code if isinstance(code, str) and code in ERROR_CODES else 'provider_error'
        super().__init__(self.code)


class AdapterCancelled(AdapterError):
    def __init__(self):
        super().__init__('cancelled')


class AdapterTransactionError(RuntimeError):
    """A turn started inside a database transaction."""


class CancellationToken:
    """Cooperative cancellation that also closes the active transport."""

    def __init__(self):
        self._event = Event()
        self._lock = Lock()
        self._closers = set()

    def cancel(self):
        self._event.set()
        with self._lock:
            closers = tuple(self._closers)
        for close in closers:
            try:
                close()
            except Exception:
                pass

    @property
    def cancelled(self):
        return self._event.is_set()

    def register_close(self, close):
        with self._lock:
            self._closers.add(close)
            cancelled = self._event.is_set()
        if cancelled:
            try:
                close()
            except Exception:
                pass
        return lambda: self._remove_close(close)

    def _remove_close(self, close):
        with self._lock:
            self._closers.discard(close)

    def raise_if_cancelled(self):
        if self._event.is_set():
            raise AdapterCancelled()


def valid_model(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}', value))


def valid_tool_name(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[a-z][a-z0-9_]{0,63}', value))


def valid_call_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:|-]{0,127}', value))


def _bounded_text(value, limit):
    return isinstance(value, str) and len(value.encode('utf-8')) <= limit


@dataclass(frozen=True)
class ChatTurn:
    """One stored turn of the conversation, copied for this request."""

    role: Literal['user', 'assistant']
    content: str

    def __post_init__(self):
        if self.role not in {'user', 'assistant'} or not _bounded_text(self.content, MAX_TEXT_BYTES):
            raise ValueError('Invalid bounded chat turn.')


@dataclass(frozen=True)
class ToolCall:
    """One tool call the model asked for. ``arguments`` is raw JSON text."""

    id: str
    name: str
    arguments: str

    def __post_init__(self):
        if (not valid_call_id(self.id) or not valid_tool_name(self.name)
                or not _bounded_text(self.arguments, MAX_TOOL_BYTES)):
            raise ValueError('Invalid bounded tool call.')


@dataclass(frozen=True)
class ToolResult:
    """One tool result the orchestrator produced. ``content`` is JSON text."""

    call_id: str
    name: str
    content: str

    def __post_init__(self):
        if (not valid_call_id(self.call_id) or not valid_tool_name(self.name)
                or not _bounded_text(self.content, MAX_TOOL_RESULT_BYTES)):
            raise ValueError('Invalid bounded tool result.')


@dataclass(frozen=True)
class Continuation:
    """Opaque provider state of one tool batch, as JSON text."""

    provider: str
    payload: str

    def __post_init__(self):
        if (not isinstance(self.provider, str) or not self.provider
                or not _bounded_text(self.payload, MAX_CONTINUATION_BYTES)):
            raise ValueError('Invalid bounded continuation.')
        try:
            json.loads(self.payload)
        except (TypeError, ValueError):
            raise ValueError('Invalid bounded continuation.') from None


@dataclass(frozen=True)
class TurnRequest:
    """A bounded copy of the instructions, history, tools and tool results.

    The first turn of a reply has no continuation and no tool results. A later
    round repeats them with the continuation of its tool batch.
    """

    instructions: str
    model: str
    max_output_tokens: int
    history: tuple[ChatTurn, ...] = ()
    language: Literal['en', 'pt-br'] = 'en'
    reasoning_effort: str = ''
    temperature: float | None = None
    tools: tuple[dict, ...] = ()
    continuation: Continuation | None = None
    tool_results: tuple[ToolResult, ...] = ()

    def __post_init__(self):
        if (not _bounded_text(self.instructions, MAX_TEXT_BYTES) or not self.instructions
                or not valid_model(self.model)
                or not isinstance(self.max_output_tokens, int) or isinstance(self.max_output_tokens, bool)
                or not 1 <= self.max_output_tokens <= 200_000
                or not isinstance(self.history, tuple) or len(self.history) > MAX_HISTORY_TURNS
                or not all(isinstance(turn, ChatTurn) for turn in self.history)
                or self.language not in {'en', 'pt-br'}
                or not isinstance(self.reasoning_effort, str)
                or self.reasoning_effort and self.reasoning_effort not in REASONING_EFFORTS
                or self.temperature is not None and not isinstance(self.temperature, (int, float))
                or isinstance(self.temperature, bool)
                or self.temperature is not None and not 0 <= self.temperature <= 2):
            raise ValueError('Invalid bounded turn request.')
        if (self.continuation is not None and not isinstance(self.continuation, Continuation)
                or not isinstance(self.tool_results, tuple) or len(self.tool_results) > 10
                or not all(isinstance(result, ToolResult) for result in self.tool_results)
                or self.tool_results and self.continuation is None):
            raise ValueError('Invalid bounded turn continuation.')
        self._validate_tools()

    def _validate_tools(self):
        if not isinstance(self.tools, tuple) or len(self.tools) > 16:
            raise ValueError('Invalid bounded tool schema.')
        names = set()
        for tool in self.tools:
            if (not isinstance(tool, dict) or set(tool) - {'name', 'description', 'parameters', 'strict'}
                    or not valid_tool_name(tool.get('name')) or tool['name'] in names
                    or not isinstance(tool.get('parameters'), dict)
                    or tool['parameters'].get('type') != 'object'
                    or 'description' in tool and not isinstance(tool['description'], str)
                    or 'strict' in tool and type(tool['strict']) is not bool):
                raise ValueError('Invalid bounded tool schema.')
            names.add(tool['name'])
        try:
            # Keep a detached copy: a caller cannot change the permitted
            # functions through the original dictionaries.
            encoded = json.dumps(self.tools, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise ValueError('Invalid bounded tool schema.') from None
        if len(encoded.encode('utf-8')) > 32_000:
            raise ValueError('Invalid bounded tool schema.')
        object.__setattr__(self, 'tools', tuple(json.loads(encoded)))


@dataclass(frozen=True)
class TextDelta:
    """Part of the visible reply text."""

    text: str

    def __post_init__(self):
        if not _bounded_text(self.text, MAX_TEXT_BYTES):
            raise ValueError('Invalid text delta.')


@dataclass(frozen=True)
class ToolBatch:
    """Every tool call of one model turn, with the state to continue it."""

    calls: tuple[ToolCall, ...]
    continuation: Continuation

    def __post_init__(self):
        identifiers = {call.id for call in self.calls} if isinstance(self.calls, tuple) else set()
        if (not isinstance(self.calls, tuple) or not 1 <= len(self.calls) <= 10
                or not all(isinstance(call, ToolCall) for call in self.calls)
                or len(identifiers) != len(self.calls)
                or not isinstance(self.continuation, Continuation)):
            raise ValueError('Invalid tool batch.')


@dataclass(frozen=True)
class UsageEvent:
    """Token usage of one turn, as the provider reported it."""

    input_tokens: int = 0
    output_tokens: int = 0

    def __post_init__(self):
        for value in (self.input_tokens, self.output_tokens):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError('Invalid usage event.')


@dataclass(frozen=True)
class FinalEvent:
    """The last event of a turn that the provider completed."""

    stop_reason: str = 'completed'

    def __post_init__(self):
        if self.stop_reason not in STOP_REASONS:
            raise ValueError('Invalid final event.')


@dataclass(frozen=True)
class ErrorEvent:
    """The last event of a turn that failed."""

    code: str = 'provider_error'

    def __post_init__(self):
        if self.code not in ERROR_CODES:
            raise ValueError('Invalid error event.')


AdapterEvent = TextDelta | ToolBatch | UsageEvent | FinalEvent | ErrorEvent

TERMINAL_EVENTS = (FinalEvent, ErrorEvent)


@dataclass(frozen=True)
class ModelInfo:
    """One model that the authenticated account can use."""

    slug: str
    label: str = ''
    reasoning_efforts: tuple[str, ...] = ()

    def __post_init__(self):
        if (not valid_model(self.slug) or not _bounded_text(self.label, 400)
                or not isinstance(self.reasoning_efforts, tuple)
                or any(effort not in REASONING_EFFORTS for effort in self.reasoning_efforts)):
            raise ValueError('Invalid model information.')


@dataclass(frozen=True)
class Capabilities:
    """What one provider supports in this application."""

    tools: bool = True
    streaming: bool = True
    continuation: bool = False
    temperature: bool = False
    reasoning_efforts: tuple[str, ...] = ()

    def __post_init__(self):
        if (not all(type(value) is bool for value in (self.tools, self.streaming, self.continuation,
                                                      self.temperature))
                or not isinstance(self.reasoning_efforts, tuple)
                or any(effort not in REASONING_EFFORTS for effort in self.reasoning_efforts)):
            raise ValueError('Invalid capabilities.')


class Adapter(Protocol):
    """One provider. Adapters are stateless between turns."""

    provider: str

    def capabilities(self) -> Capabilities:
        ...

    def list_models(self) -> tuple[ModelInfo, ...]:
        ...

    def turn(self, request: TurnRequest, cancellation: CancellationToken) -> Iterator[AdapterEvent]:
        ...


def outside_transaction():
    """Refuse a provider turn inside a database transaction."""
    if any(database.in_atomic_block for database in connections.all(initialized_only=True)):
        raise AdapterTransactionError('A provider turn must run outside database transactions.')


def stream_turn(adapter, request, cancellation):
    """Yield the events of one turn and exactly one terminal event.

    The orchestrator calls this instead of ``adapter.turn``: it checks
    cancellation between events, bounds the visible text, and converts every
    failure into an ErrorEvent with a normalized code.
    """
    iterator = None
    text_bytes = 0
    try:
        outside_transaction()
        cancellation.raise_if_cancelled()
        iterator = iter(adapter.turn(request, cancellation))
        while True:
            outside_transaction()
            cancellation.raise_if_cancelled()
            try:
                event = next(iterator)
            except StopIteration:
                yield ErrorEvent('interrupted')
                return
            if not isinstance(event, (TextDelta, ToolBatch, UsageEvent, FinalEvent, ErrorEvent)):
                raise AdapterError('invalid_response')
            if isinstance(event, TextDelta):
                text_bytes += len(event.text.encode('utf-8'))
                if text_bytes > MAX_TEXT_BYTES:
                    yield ErrorEvent('limit_exceeded')
                    return
            yield event
            if isinstance(event, TERMINAL_EVENTS):
                return
    except AdapterError as error:
        yield ErrorEvent(error.code)
    except (OSError, TimeoutError):
        yield ErrorEvent('transport_error')
    except AdapterTransactionError:
        raise
    except Exception:
        yield ErrorEvent('provider_error')
    finally:
        if iterator is not None and callable(getattr(iterator, 'close', None)):
            try:
                iterator.close()
            except Exception:
                # A transport close error must not replace a terminal event or
                # expose an adapter exception, which can hold credentials.
                pass
