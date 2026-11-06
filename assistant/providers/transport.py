# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Bounded HTTP transport and stream parsing for the provider adapters.

The transport uses the standard-library HTTP client. It makes no redirect, uses
no environment proxy and never retries, because a retry can duplicate a paid
provider turn (docs/v2/assistant.md, "Provider gateway").

Call shape, which every test double must accept:

    transport(method, url, *, headers, data=None, stream=False,
              cancellation=None, deadline=None, total_timeout=None,
              allowed_base=None) -> TransportResponse

``headers`` is a mapping of header names to values. ``data`` is a JSON object
that the transport encodes. ``stream`` asks for a server-sent event body.
``allowed_base`` is the operator allowlist entry of a compatible endpoint; the
fixed provider endpoints pass ``None``.

Exceptions carry only a normalized code from ``base.ERROR_CODES``. Provider text
can repeat submitted private data, and a header can hold a credential, so
neither ever reaches an exception, a log record or an event.
"""
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
import json
import logging
import socket
import ssl
from threading import Timer
import time
from urllib import error, parse, request

from django.views.decorators.debug import sensitive_variables

from assistant.providers.base import AdapterError, CancellationToken

# Timeouts in seconds. The connect and read bounds are per socket operation;
# the total bound covers one complete call, including a long stream.
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 15
TOTAL_TIMEOUT = 90
# A compatible endpoint can be a local model server, which answers slowly.
COMPATIBLE_TOTAL_TIMEOUT = 300

# Read bounds. One server-sent event is small; a model catalogue is not.
MAX_EVENT_BYTES = 512 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_ERROR_BYTES = 64 * 1024
MAX_REQUEST_BYTES = 512 * 1024

# Header names whose value is a credential. A log record shows the name only.
CREDENTIAL_HEADERS = frozenset({'authorization', 'x-api-key', 'api-key', 'cookie'})

logger = logging.getLogger(__name__)


def redact(value):
    """Return a value that holds no credential.

    Used for any text that could carry a header value. ``Bearer`` tokens and
    ``x-api-key`` values are replaced by a fixed marker.
    """
    if not isinstance(value, str):
        return 'redacted'
    lowered = value.lower()
    for marker in ('bearer ', 'x-api-key', 'api-key', 'sk-'):
        if marker in lowered:
            return 'redacted'
    return value


def header_names(headers):
    """Return the sorted header names, never a header value."""
    try:
        return ','.join(sorted(str(name).lower() for name in dict(headers)))
    except (TypeError, ValueError):
        return 'unknown'


def log_failure(code, *, status=0, stage='request', detail='unknown'):
    """Log one transport or protocol failure with fixed values only."""
    logger.warning(
        'assistant provider transport code=%s status=%s stage=%s detail=%s',
        code if isinstance(code, str) else 'unknown',
        status if type(status) is int and 0 <= status <= 599 else 0,
        stage if isinstance(stage, str) and len(stage) <= 40 else 'other',
        redact(detail) if isinstance(detail, str) and len(detail) <= 40 else 'other',
    )


def fail(code, *, status=0, stage='request', detail='unknown'):
    """Log the failure and raise the normalized error."""
    log_failure(code, status=status, stage=stage, detail=detail)
    raise AdapterError(code)


@dataclass(frozen=True)
class TransportResponse:
    """One provider answer. ``stream`` carries a server-sent event body."""

    status: int
    content_type: str = ''
    body: dict | None = field(default=None, repr=False)
    stream: object = field(default=None, repr=False)


def _unique_pairs(pairs):
    """Refuse a repeated JSON key, which can hide a second value."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key.')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError('Nonfinite JSON constant.')


def load_json(raw, *, stage='body'):
    """Decode bounded JSON text. A malformed body is an invalid response."""
    if isinstance(raw, bytes):
        try:
            raw = raw.decode('utf-8')
        except UnicodeError:
            fail('invalid_response', stage=stage, detail='encoding')
    try:
        return json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    except (TypeError, ValueError, RecursionError):
        fail('invalid_response', stage=stage, detail='json')


def dump_json(value, limit, *, code='limit_exceeded', stage='body'):
    """Encode a value and keep it inside ``limit`` bytes."""
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    except (TypeError, ValueError, RecursionError):
        fail('invalid_response', stage=stage, detail='encode')
    if len(encoded.encode('utf-8')) > limit:
        fail(code, stage=stage, detail='size')
    return encoded


def normalize_base_url(value):
    """Return the comparable form of a base URL: no trailing slash, lowercase host."""
    if not isinstance(value, str) or not value.strip():
        return ''
    parts = parse.urlsplit(value.strip())
    if parts.scheme not in {'http', 'https'} or not parts.netloc or parts.query or parts.fragment:
        return ''
    path = parts.path.rstrip('/')
    return parse.urlunsplit((parts.scheme, parts.netloc.lower(), path, '', ''))


# IPv6 prefixes whose last 32 bits carry an IPv4 address: NAT64 (RFC 6052 and
# the local-use prefix of RFC 8215), IPv4-compatible and IPv4-mapped addresses.
# A NAT64 gateway translates 64:ff9b::a00:1 to 10.0.0.1, although the
# ipaddress module reports the IPv6 form as global.
_EMBEDDED_IPV4 = tuple(ip_network(prefix) for prefix in (
    '64:ff9b::/96', '64:ff9b:1::/48', '::/96', '::ffff:0:0/96'))


def _addresses(address):
    """Return ``address`` and the IPv4 address that it embeds, if any."""
    found = [address]
    if isinstance(address, IPv6Address) and any(address in network for network in _EMBEDDED_IPV4):
        found.append(IPv4Address(int(address) & 0xFFFFFFFF))
    return found


def _loopback(host):
    if host in {'localhost', 'localhost.localdomain'}:
        return True
    try:
        return ip_address(host.strip('[]')).is_loopback
    except ValueError:
        return False


def check_endpoint(url, allowed_base):
    """Check one compatible endpoint before the socket is opened.

    Three rules protect the installation against a request to an internal
    address (docs/v2/assistant.md, "Endpoint safety"):

    * the URL must stay inside the operator allowlist entry;
    * it must use HTTPS, unless the host is a loopback address;
    * every address that the host resolves to must match the allowlist entry:
      a loopback entry may resolve only to loopback addresses, and a public
      entry only to global addresses. This refuses a name whose answer points
      into the private network.

    Accepted limit: the check runs immediately before the call, so a name that
    changes its answer between the check and the connection is not covered.
    Transport Layer Security needs the name, so the socket cannot be pinned to
    the checked address without losing certificate validation.
    """
    base = normalize_base_url(allowed_base)
    if not base or not isinstance(url, str) or not (url == base or url.startswith(base + '/')):
        fail('endpoint_not_allowed', stage='endpoint', detail='allowlist')
    parts = parse.urlsplit(url)
    host = parts.hostname or ''
    loopback_host = _loopback(host)
    if parts.scheme != 'https' and not loopback_host:
        fail('endpoint_not_allowed', stage='endpoint', detail='scheme')
    try:
        resolved = socket.getaddrinfo(host, parts.port or (443 if parts.scheme == 'https' else 80),
                                      type=socket.SOCK_STREAM)
    except OSError:
        fail('unavailable', stage='endpoint', detail='resolve')
    if not resolved:
        fail('unavailable', stage='endpoint', detail='resolve')
    for item in resolved:
        try:
            address = ip_address(item[4][0])
        except ValueError:
            fail('endpoint_not_allowed', stage='endpoint', detail='address')
        if loopback_host and not address.is_loopback:
            fail('endpoint_not_allowed', stage='endpoint', detail='rebind')
        # A public entry needs a global address, and a global embedded IPv4
        # address too: the gateway connects to the embedded address.
        if not loopback_host and not all(item.is_global for item in _addresses(address)):
            fail('endpoint_not_allowed', stage='endpoint', detail='private')


class _NoRedirects(request.HTTPRedirectHandler):
    """Refuse every redirect: a redirect can move a credential to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _raw_socket(response):
    return getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)


class HTTPStream:
    """A bounded, closeable server-sent event body.

    The stream closes on the total deadline and on cancellation. ``close``
    shuts the socket down first, because a blocked read does not return when
    only the buffered reader is closed.
    """

    def __init__(self, response, cancellation, deadline):
        self.response = response
        self.deadline = deadline
        self.closed = False
        self._timer = Timer(max(0, deadline - time.monotonic()), self.close)
        self._timer.daemon = True
        self._unregister = cancellation.register_close(self.close)
        if not self.closed:
            self._timer.start()

    def _check(self):
        if time.monotonic() >= self.deadline:
            fail('timeout', stage='stream', detail='total')

    def readline(self, limit):
        self._check()
        return self.response.readline(limit)

    def read(self, limit):
        self._check()
        return self.response.read(limit)

    def close(self):
        if self.closed:
            return
        self.closed = True
        timer = getattr(self, '_timer', None)
        if timer is not None:
            timer.cancel()
        unregister = getattr(self, '_unregister', None)
        if unregister is not None:
            unregister()
        raw = _raw_socket(self.response)
        try:
            if raw is not None:
                raw.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.response.close()
        except Exception:
            pass


# A named client for every provider request. Some gateways refuse the default
# urllib User-Agent: Groq's edge answered 403 (Cloudflare error 1010) to it in
# the checkpoint C2 probes of 2026-11-06. The value holds no installation data.
USER_AGENT = 'TuxedoFinance (+https://github.com/HenriqueMayer/TuxedoFinance)'


class HTTPTransport:
    """The only transport that opens a socket. Tests inject a double instead."""

    # The headers hold the credential; a debug page shows a mask for them.
    @sensitive_variables('headers', 'query')
    def __call__(self, method, url, *, headers, data=None, stream=False, cancellation=None,
                 deadline=None, total_timeout=None, allowed_base=None):
        cancellation = cancellation or CancellationToken()
        cancellation.raise_if_cancelled()
        if method not in {'GET', 'POST'} or not isinstance(url, str):
            fail('transport_error', stage='request', detail='target')
        # Only an allowlisted compatible endpoint may use plain HTTP, and only
        # for a loopback address, which check_endpoint confirms.
        if not url.startswith('https://') and not (allowed_base and url.startswith('http://')):
            fail('transport_error', stage='request', detail='target')
        if allowed_base is not None:
            check_endpoint(url, allowed_base)
        limit = total_timeout or TOTAL_TIMEOUT
        deadline = time.monotonic() + limit if deadline is None else deadline
        body = None
        if data is not None:
            body = dump_json(data, MAX_REQUEST_BYTES, stage='request').encode('utf-8')
        opened = None
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                fail('timeout', stage='request', detail='total')
            opener = request.build_opener(
                request.ProxyHandler({}), _NoRedirects(),
                request.HTTPSHandler(context=ssl.create_default_context()),
            )
            sent = dict(headers)
            if not any(str(name).lower() == 'user-agent' for name in sent):
                sent['User-Agent'] = USER_AGENT
            query = request.Request(url, data=body, headers=sent, method=method)
            try:
                response = opener.open(query, timeout=min(CONNECT_TIMEOUT, remaining))
            except error.HTTPError as rejected:
                response = rejected
            # urllib applies one timeout to connect and read. Lower it to the
            # read bound once the response head has arrived.
            raw = _raw_socket(response)
            if raw is not None:
                try:
                    raw.settimeout(READ_TIMEOUT)
                except OSError:
                    pass
            opened = HTTPStream(response, cancellation, deadline)
            content_type = response.headers.get_content_type() if response.headers else ''
            status = getattr(response, 'status', 0) or 0
            if status != 200:
                return self._failure(opened, status, content_type, cancellation)
            if stream:
                result = TransportResponse(status, content_type=content_type, stream=opened)
                opened = None
                return result
            raw_body = opened.read(MAX_RESPONSE_BYTES + 1)
            cancellation.raise_if_cancelled()
            if len(raw_body) > MAX_RESPONSE_BYTES:
                fail('limit_exceeded', status=status, stage='body', detail='size')
            return TransportResponse(status, content_type=content_type,
                                     body=load_json(raw_body, stage='body'))
        except AdapterError:
            raise
        except (TimeoutError, socket.timeout):
            cancellation.raise_if_cancelled()
            fail('timeout', stage='request', detail='socket')
        except Exception:
            cancellation.raise_if_cancelled()
            if time.monotonic() >= deadline:
                fail('timeout', stage='request', detail='total')
            fail('transport_error', stage='request', detail='socket')
        finally:
            if opened is not None:
                opened.close()

    @staticmethod
    def _failure(opened, status, content_type, cancellation):
        """Read a bounded error body. Free provider text is discarded."""
        body = {}
        if content_type == 'application/json':
            raw = opened.read(MAX_ERROR_BYTES + 1)
            cancellation.raise_if_cancelled()
            if len(raw) <= MAX_ERROR_BYTES:
                try:
                    decoded = json.loads(raw.decode('utf-8'))
                except (ValueError, UnicodeError, RecursionError):
                    decoded = None
                if isinstance(decoded, dict):
                    body = decoded
        return TransportResponse(status, content_type=content_type, body=body)


def status_code(status):
    """Return the normalized code of one HTTP status.

    Each adapter can make the code more exact from the machine values of the
    error body; the status decides the admission failures.
    """
    codes = {400: 'request_rejected', 401: 'unauthorized', 403: 'permission_denied',
             404: 'invalid_model', 413: 'limit_exceeded', 422: 'request_rejected',
             429: 'rate_limited', 500: 'provider_error', 502: 'unavailable',
             503: 'unavailable', 504: 'unavailable', 529: 'unavailable'}
    if type(status) is not int or not 100 <= status <= 599:
        return 'invalid_response'
    return codes.get(status, 'provider_error' if status >= 500 else 'request_rejected')


def check_content_type(response, expected):
    """Refuse a body whose content type is not the expected one."""
    if response.content_type != expected:
        fail('invalid_response', status=response.status, stage='content_type',
             detail=expected)


def iter_events(source, cancellation, deadline):
    """Yield the data payload of each server-sent event, as bytes.

    One event ends at an empty line. ``event:`` names are not needed: every
    provider repeats the type inside the JSON payload. End of file ends the
    iteration without a value, so the caller decides whether the stream was
    complete.
    """
    chunks, size = [], 0
    while True:
        cancellation.raise_if_cancelled()
        if time.monotonic() >= deadline:
            fail('timeout', stage='stream', detail='total')
        try:
            line = source.readline(MAX_EVENT_BYTES + 1)
        except AdapterError:
            raise
        except (TimeoutError, socket.timeout):
            cancellation.raise_if_cancelled()
            fail('timeout', stage='stream', detail='read')
        except Exception:
            # A cancel closes the socket, so a closed-socket error after a
            # cancel is reported as a cancellation, not as a transport failure.
            cancellation.raise_if_cancelled()
            fail('transport_error', stage='stream', detail='read')
        cancellation.raise_if_cancelled()
        if not isinstance(line, bytes):
            fail('invalid_response', stage='stream', detail='type')
        if not line:
            return
        size += len(line)
        if size > MAX_EVENT_BYTES:
            fail('limit_exceeded', stage='stream', detail='event')
        line = line.rstrip(b'\r\n')
        if line:
            if line.startswith(b'data:'):
                chunks.append(line[5:].lstrip(b' '))
            continue
        if not chunks:
            size = 0
            continue
        payload = b'\n'.join(chunks)
        chunks, size = [], 0
        yield payload
