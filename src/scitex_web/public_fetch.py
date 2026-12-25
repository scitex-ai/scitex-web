"""Fetch an address given by someone else, from the public internet only.

For every server that opens an address a person, a paper or a file names::

    from scitex_web.public_fetch import AddressRefused, fetch_public

    page = fetch_public(url, max_bytes=20_000_000)
    page.body, page.content_type, page.url     # the address after redirects

The host is resolved once, every address it has must be public, and the
connection goes to exactly that address: a second lookup cannot lead it into
the machine's own network. Every redirect is checked the same way. The Host
header, TLS name and certificate check keep the original name. The proxy and
the ``.netrc`` of the machine are not used: a proxy would connect in our place,
unchecked, and a stored password belongs to no host that somebody else names.

:func:`fetch_public_url` answers with the open ``requests`` response, for a body
that is written to disk as it comes. :func:`public_addresses` is for another
protocol (SSH, Git): connect to one of the addresses it returns, not to the name.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
from dataclasses import dataclass, field
from typing import Mapping, Optional
from urllib.parse import urljoin, urlparse

__all__ = [
    "AddressRefused",
    "BodyRefused",
    "Fetched",
    "fetch_public",
    "fetch_public_url",
    "is_public_address",
    "is_safe_public_url",
    "out_of_time",
    "public_addresses",
]

MAX_BYTES = 50 * 1024 * 1024
_ALLOWED_SCHEMES = ("http", "https")
_MAX_REDIRECTS = 5
_DEFAULT_TIMEOUT = 30
_LONGEST_URL = 8192
#: The only IPv6 range that is routed on the internet ...
_ROUTED = ipaddress.ip_network("2000::/3")
#: ... and the ranges in it, and beside it, that carry an IPv4 address of any kind.
_CARRIERS = tuple(
    map(ipaddress.ip_network, ("64:ff9b::/96", "2002::/16", "2001::/32"))
)


class AddressRefused(ValueError):
    """The address is not one of the public internet, or cannot be understood."""


class BodyRefused(RuntimeError):
    """The answer is larger, or takes longer, than the caller allows."""


@dataclass(frozen=True)
class Fetched:
    """A whole answer; ``url`` is where the redirects led, header names are lower case."""

    url: str
    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()


def is_public_address(address: str) -> bool:
    """Whether everyone on the internet reaches the IP *address*.

    False for private, loopback, link-local (169.254/16, cloud metadata), shared
    (100.64/10, carrier and VPN networks), reserved, multicast and unspecified
    addresses, for an IPv6 address that is not routed on the internet or carries
    an IPv4 one (6to4, Teredo, NAT64), and for a text that is no address.
    """
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if ip.version == 6:
        if ip.ipv4_mapped:
            return is_public_address(str(ip.ipv4_mapped))
        if ip not in _ROUTED or any(ip in network for network in _CARRIERS):
            return False
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def public_addresses(host: str, port: int) -> list[tuple[int, str]]:
    """Resolve *host* once: ``[(family, ip), ...]``, all of them public.

    :class:`AddressRefused` if the host does not resolve or if ANY of its
    addresses is not public. Connect to one of the returned addresses: the
    address that was looked at is then the address that is reached.
    """
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError) as exc:
        raise AddressRefused(f"host {host!r} does not resolve: {exc}") from exc
    if not infos:
        raise AddressRefused(f"host {host!r} does not resolve")
    addresses: list[tuple[int, str]] = []
    for info in infos:
        family, ip = info[0], info[4][0]
        if not is_public_address(ip):
            raise AddressRefused(f"host {host!r} resolves to non-public address {ip}")
        addresses.append((family, ip))
    return addresses


def _target(url: str) -> tuple[str, str, int]:
    """``(scheme, host, port)`` of an http(s) address."""
    if not isinstance(url, str) or len(url) > _LONGEST_URL:
        raise AddressRefused("not an address")
    if any(ord(sign) < 32 or ord(sign) == 127 for sign in url):
        raise AddressRefused("the address holds a control character")
    try:
        parsed = urlparse(url)
        scheme, host = parsed.scheme, parsed.hostname
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise AddressRefused(f"the address cannot be understood: {exc}") from exc
    if scheme not in _ALLOWED_SCHEMES:
        raise AddressRefused(f"scheme {scheme!r} not allowed (http/https only)")
    if not host:
        raise AddressRefused("URL has no host")
    return scheme, host, port


def is_safe_public_url(url: str) -> tuple[bool, str]:
    """``(True, "")`` if *url* leads to a public host now, else ``(False, reason)``.

    For an early answer to the person only. Whoever fetches afterwards uses
    :func:`fetch_public` or :func:`fetch_public_url`, which look and connect in
    one: the name may lead elsewhere a moment later.
    """
    try:
        _scheme, host, port = _target(url)
        public_addresses(host, port)
    except AddressRefused as exc:
        return False, str(exc)
    return True, ""


class _Deadline:
    """Ends every connection of one fetch when its time is over.

    A limit per wait is no limit: a server that sends one byte a second never
    lets a wait run out. Shutting the socket down ends whatever waits on it.
    """

    def __init__(self, seconds: float):
        self.passed = False
        self._sockets: list = []
        self._lock = threading.Lock()
        self._timer = threading.Timer(max(seconds, 0), self._stop)
        self._timer.daemon = True
        self._timer.start()

    def watch(self, sock) -> None:
        """A second handle on the connection: TLS and http.client take over *sock*."""
        with self._lock:
            self._sockets.append(sock.dup())
        if self.passed:
            self._stop()

    def _stop(self) -> None:
        self.passed = True
        self._drop(end=True)

    def finish(self) -> None:
        self._timer.cancel()
        self._drop(end=False)

    def _drop(self, end: bool) -> None:
        with self._lock:
            handles, self._sockets = self._sockets, []
        for handle in handles:
            try:
                if end:
                    handle.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass  # ended already
            finally:
                handle.close()


def _pinned_ip_adapter(pinned_ip: str, *, connector=None, deadline=None):
    """A requests ``HTTPAdapter`` whose connections all go to *pinned_ip*.

    Only the socket factory of each connection (``_new_conn``) is replaced. Its
    ``host`` stays the name, so the ``Host`` header, TLS SNI and the check of the
    certificate use the name; in urllib3 2.x changing ``_dns_host`` would change
    all three. *connector* is given by tests.
    """
    from requests.adapters import HTTPAdapter
    from urllib3.util import connection as _u3conn

    def _guarded_new_conn(conn):
        def _new_conn():
            connect = connector if connector is not None else _u3conn.create_connection
            sock = connect(
                (pinned_ip, conn.port),
                conn.timeout,
                source_address=conn.source_address,
                socket_options=conn.socket_options,
            )
            if deadline is not None:
                deadline.watch(sock)
            return sock

        return _new_conn

    class _PinnedIPAdapter(HTTPAdapter):
        def _pin(self, pool):
            if getattr(pool, "_ssrf_pinned", False):
                return pool
            original_new_conn = pool._new_conn

            def _pool_new_conn():
                conn = original_new_conn()
                conn._new_conn = _guarded_new_conn(conn)
                return conn

            pool._new_conn = _pool_new_conn
            pool._ssrf_pinned = True
            return pool

        # requests >= 2.32
        def get_connection_with_tls_context(
            self, request, verify, proxies=None, cert=None
        ):
            pool = super().get_connection_with_tls_context(
                request, verify, proxies=proxies, cert=cert
            )
            return self._pin(pool)

        # requests < 2.32
        def get_connection(self, url, proxies=None):  # pragma: no cover
            pool = super().get_connection(url, proxies=proxies)
            return self._pin(pool)

    return _PinnedIPAdapter()


def fetch_public_url(
    url: str,
    *,
    timeout: float = _DEFAULT_TIMEOUT,
    seconds: Optional[float] = None,
    headers: Optional[Mapping[str, str]] = None,
    max_redirects: int = _MAX_REDIRECTS,
    _resolver=None,
    _connector=None,
):
    """GET *url* as the module says; the open, streaming ``requests.Response``.

    :class:`AddressRefused` (a ``ValueError``) for an address that is not public
    or not http(s), on the way of the redirects too, for a redirect that names no
    address and for too many of them; ``requests`` errors as for any request.

    *timeout* is for each wait on the network. *seconds* is for all of it, the
    redirects and the body that the caller reads: then the connection ends, and
    :func:`out_of_time` says so (a body can simply stop there). The caller
    limits the size and closes the response. ``_resolver`` and ``_connector`` are
    given by tests.
    """
    import requests  # lazy: the checks above need the standard library only

    resolve = _resolver if _resolver is not None else public_addresses
    deadline = None if seconds is None else _Deadline(seconds)
    try:
        resp, session = _follow(
            requests, url, resolve, _connector, deadline, timeout, headers, max_redirects
        )
    except BaseException:
        if deadline is not None:
            deadline.finish()
        raise
    close = resp.close

    def close_all():
        close()
        session.close()
        if deadline is not None:
            deadline.finish()

    resp.close = close_all
    resp._deadline = deadline
    return resp


def out_of_time(response) -> bool:
    """Whether *response* of :func:`fetch_public_url` was ended by its *seconds*."""
    deadline = getattr(response, "_deadline", None)
    return deadline is not None and deadline.passed


def _follow(
    requests, url, resolve, connector, deadline, timeout, headers, max_redirects
):
    """The answer at the end of the redirects, and the session that holds it."""
    current = url
    for _ in range(max_redirects + 1):
        scheme, host, port = _target(current)
        address = resolve(host, port)[0][1]
        session = requests.Session()
        session.trust_env = False
        session.mount(
            f"{scheme}://",
            _pinned_ip_adapter(address, connector=connector, deadline=deadline),
        )
        try:
            resp = session.get(
                current,
                timeout=timeout,
                stream=True,
                allow_redirects=False,
                headers=headers,
            )
        except BaseException:
            session.close()
            raise
        if resp.is_redirect or resp.is_permanent_redirect:
            location = resp.headers.get("Location")
            resp.close()
            session.close()
            if not location:
                raise AddressRefused("redirect without a Location header")
            current = urljoin(current, location)
            continue
        return resp, session
    raise AddressRefused("too many redirects")


def fetch_public(
    url: str,
    *,
    max_bytes: int = MAX_BYTES,
    timeout: float = _DEFAULT_TIMEOUT,
    seconds: Optional[float] = None,
    headers: Optional[Mapping[str, str]] = None,
    max_redirects: int = _MAX_REDIRECTS,
    _resolver=None,
    _connector=None,
) -> Fetched:
    """GET *url* as the module says and read the whole answer.

    *timeout* is for each wait on the network, *seconds* for all of it (twice
    *timeout* when left out). :class:`BodyRefused` when the answer is larger than
    *max_bytes*; a ``requests`` error or :class:`BodyRefused` when the time is
    over. Any status is an answer.
    """
    import requests

    resp = fetch_public_url(
        url,
        timeout=timeout,
        seconds=2 * timeout if seconds is None else seconds,
        headers=headers,
        max_redirects=max_redirects,
        _resolver=_resolver,
        _connector=_connector,
    )
    body = bytearray()
    try:
        for chunk in resp.iter_content(chunk_size=1 << 16):
            body += chunk
            if len(body) > max_bytes:
                raise BodyRefused(f"the answer is larger than {max_bytes} bytes")
        if out_of_time(resp):  # what came is only a part
            raise BodyRefused("the answer took too long")
        return Fetched(
            url=resp.url,
            status=resp.status_code,
            headers={name.lower(): value for name, value in resp.headers.items()},
            body=bytes(body),
        )
    except requests.RequestException as exc:
        if out_of_time(resp):
            raise BodyRefused("the answer took too long") from exc
        raise
    finally:
        resp.close()


# EOF
