"""The connection goes to the address that was checked, on every redirect."""
from __future__ import annotations

import contextlib
import http.server
import os
import socket
import threading
import time

import pytest
import requests

from scitex_web.public_fetch import (
    AddressRefused,
    BodyRefused,
    _pinned_ip_adapter,
    fetch_public,
    fetch_public_url,
    is_safe_public_url,
    out_of_time,
    public_addresses,
)


# --------------------------------------------------------------------------- #
# is_safe_public_url — host validation (no network: IP literals / localhost)   #
# --------------------------------------------------------------------------- #
def test_rejects_loopback_ip():
    # Arrange
    url = "http://127.0.0.1:3000/api/v1/user"
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is False


def test_rejects_cloud_metadata_ip():
    # Arrange
    url = "http://169.254.169.254/latest/meta-data/iam/security-credentials/"
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is False


def test_rejects_rfc1918_private_ip():
    # Arrange
    url = "http://10.0.0.5/"
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is False


def test_rejects_ipv6_loopback():
    # Arrange
    url = "http://[::1]:5432/"
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is False


def test_rejects_non_http_scheme():
    # Arrange
    url = "file:///etc/passwd"
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is False


def test_rejects_localhost_hostname():
    # Arrange
    url = "http://localhost/"
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is False


def test_allows_a_public_ip():
    # Arrange
    url = "http://93.184.216.34/"  # a public address literal (no DNS needed)
    # Act
    safe, _reason = is_safe_public_url(url)
    # Assert
    assert safe is True


# --------------------------------------------------------------------------- #
# public_addresses — single resolution, reject any non-public         #
# --------------------------------------------------------------------------- #
def test_resolve_rejects_private_literal_host():
    # Arrange
    host, port = "10.0.0.5", 80
    # Act
    # Assert
    with pytest.raises(ValueError):
        public_addresses(host, port)


def test_resolve_returns_public_literal_host():
    # Arrange
    host, port = "93.184.216.34", 80
    # Act
    addresses = public_addresses(host, port)
    # Assert
    assert addresses == [(socket.AF_INET, "93.184.216.34")]


# --------------------------------------------------------------------------- #
# Hand-rolled collaborators (passed as arguments — dependency injection)        #
# --------------------------------------------------------------------------- #
class _CountingResolver:
    """Stands in for the host resolver; records how many times it is called."""

    def __init__(self, addresses):
        self.addresses = addresses
        self.calls = 0

    def __call__(self, host, port):
        self.calls += 1
        return list(self.addresses)


class _RecordingConnector:
    """Stands in for urllib3's socket connector; records the target IP and
    aborts before any real network I/O."""

    def __init__(self):
        self.targets = []

    def __call__(self, address, timeout=None, source_address=None, socket_options=None):
        self.targets.append(address[0])
        raise ConnectionRefusedError(f"test-blocked connect to {address[0]}")


# --------------------------------------------------------------------------- #
# fetch_public_url — refuse / pin / single-resolution                          #
# --------------------------------------------------------------------------- #
def test_fetch_rejects_non_http_scheme():
    # Arrange
    url = "file:///etc/passwd"
    # Act
    # Assert
    with pytest.raises(ValueError):
        fetch_public_url(url)


def test_fetch_refuses_private_host():
    # Arrange
    url = "http://10.0.0.5/secret"
    # Act
    # Assert
    with pytest.raises(ValueError):
        fetch_public_url(url, timeout=2)


def test_fetch_makes_no_connection_when_host_is_private():
    # Arrange
    connector = _RecordingConnector()
    # Act
    with contextlib.suppress(ValueError):
        fetch_public_url("http://10.0.0.5/secret", timeout=2, _connector=connector)
    # Assert
    assert connector.targets == []


def test_fetch_connects_only_to_the_single_vetted_ip():
    # Arrange: the host would rebind to 169.254.169.254 on a second lookup, but
    # fetch resolves once (to the public IP) and pins it.
    resolver = _CountingResolver([(socket.AF_INET, "93.184.216.34")])
    connector = _RecordingConnector()
    # Act
    with contextlib.suppress(Exception):
        fetch_public_url(
            "http://rebind.evil/file.bin", timeout=2,
            _resolver=resolver, _connector=connector,
        )
    # Assert: the socket targeted only the vetted public IP, never an internal one.
    assert connector.targets == ["93.184.216.34"]


def test_fetch_resolves_host_exactly_once():
    # Arrange
    resolver = _CountingResolver([(socket.AF_INET, "93.184.216.34")])
    connector = _RecordingConnector()
    # Act
    with contextlib.suppress(Exception):
        fetch_public_url(
            "http://rebind.evil/file.bin", timeout=2,
            _resolver=resolver, _connector=connector,
        )
    # Assert
    assert resolver.calls == 1


# --------------------------------------------------------------------------- #
# real loopback server: the pin connects to the given IP, keeps the Host header #
# --------------------------------------------------------------------------- #
class _EchoHostHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = ("HOST=" + self.headers.get("Host", "")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence access logging
        pass


@pytest.fixture
def loopback_server():
    srv = http.server.HTTPServer(("127.0.0.1", 0), _EchoHostHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()


def test_pinned_adapter_connects_to_ip_and_preserves_host_header(loopback_server):
    # Arrange: pin to loopback; the URL host is a name that never resolves, so a
    # response at all proves the socket used the pinned IP and the Host header
    # echoed back is the original hostname (vhost / SNI correctness).
    import requests

    session = requests.Session()
    session.mount("http://", _pinned_ip_adapter("127.0.0.1"))
    # Act
    resp = session.get(f"http://pinned-not-real.invalid:{loopback_server}/", timeout=5)
    # Assert
    assert resp.text == f"HOST=pinned-not-real.invalid:{loopback_server}"


def test_fetch_streams_body_from_pinned_ip(loopback_server):
    # Arrange: inject a resolver returning the loopback server's IP (loopback is
    # otherwise refused) so the real connect + stream path is exercised.
    def resolver(host, port):
        return [(socket.AF_INET, "127.0.0.1")]

    # Act
    resp = fetch_public_url(
        f"http://download.example:{loopback_server}/f.bin",
        timeout=5,
        _resolver=resolver,
    )
    body = b"".join(resp.iter_content(chunk_size=8192))
    # Assert
    assert body == f"HOST=download.example:{loopback_server}".encode()


# --------------------------------------------------------------------------- #
# the machine's own settings stay out of it                                    #
# --------------------------------------------------------------------------- #
class _Site(http.server.BaseHTTPRequestHandler):
    """``/big`` is large, ``/away`` leads inside, everything else names the caller."""

    def do_GET(self):
        self.server.asked.append((self.path, self.headers.get("Authorization")))
        if self.path == "/away":
            self.send_response(302)
            self.send_header("Location", "http://10.0.0.5/secret")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/drip"):
            self._drip()
            return
        body = b"x" * (300_000 if self.path == "/big" else 5)
        self.send_response(200)
        self.send_header("Content-Type", "Text/HTML; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(body)

    def _drip(self):
        """One byte each tenth of a second: in the headers, or in a body with or without a length."""
        with contextlib.suppress(OSError):
            if self.path != "/drip-headers":
                self.send_response(200)
                if self.path == "/drip-length":
                    self.send_header("Content-Length", "1000")
                self.end_headers()
            else:
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            for _ in range(300):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(0.1)

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    srv.asked = []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _only_this_machine(host, port):
    """Looks a host up as the module does, but lets the site of the test through."""
    if host == "site.example":
        return [(socket.AF_INET, "127.0.0.1")]
    return public_addresses(host, port)


def _get(site, path, **more):
    url = f"http://site.example:{site.server_address[1]}{path}"
    return fetch_public(url, timeout=5, _resolver=_only_this_machine, **more)


@pytest.fixture
def machine_settings(tmp_path):
    """A machine with a proxy and a stored password for the site."""
    netrc = tmp_path / "netrc"
    netrc.write_text("machine site.example login me password stored\n")
    netrc.chmod(0o600)
    names = {"NETRC": str(netrc), "http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}
    before = {name: os.environ.get(name) for name in names}
    os.environ.update(names)
    yield
    for name, value in before.items():
        os.environ.pop(name, None)
        if value is not None:
            os.environ[name] = value


def test_a_stored_password_of_the_machine_is_not_sent(site, machine_settings):
    # Arrange
    path = "/page"
    # Act
    _get(site, path)
    # Assert: reached although the proxy is dead, and without a password.
    assert site.asked == [("/page", None)]


# --------------------------------------------------------------------------- #
# fetch_public: the whole answer, within limits                                #
# --------------------------------------------------------------------------- #
def test_the_whole_answer_comes_with_its_type(site):
    # Arrange
    path = "/page"
    # Act
    page = _get(site, path)
    # Assert
    assert (page.status, page.content_type, page.body) == (200, "text/html", b"xxxxx")


def test_an_answer_beyond_the_size_is_refused(site):
    # Arrange
    path = "/big"
    # Act
    refused = pytest.raises(BodyRefused)
    # Assert
    with refused:
        _get(site, path, max_bytes=100_000)


@pytest.mark.parametrize("path", ["/drip", "/drip-length", "/drip-headers"])
def test_a_server_that_drips_is_left_in_time(site, path):
    # Arrange
    began = time.monotonic()
    # Act
    try:
        got = _get(site, path, seconds=0.8).body
    except (BodyRefused, requests.RequestException):
        got = None
    # Assert
    assert (got, time.monotonic() - began < 4) == (None, True)


def test_a_body_the_caller_reads_ends_in_time_and_says_so(site):
    # Arrange
    url = f"http://site.example:{site.server_address[1]}/drip"
    resp = fetch_public_url(url, timeout=5, seconds=0.8, _resolver=_only_this_machine)
    # Act
    with contextlib.suppress(requests.RequestException):
        b"".join(resp.iter_content(1 << 16))
    late = out_of_time(resp)
    resp.close()
    # Assert
    assert late


def test_after_an_answer_in_time_nothing_of_the_fetch_is_left(site):
    # Arrange
    before = threading.active_count()
    # Act
    _get(site, "/page", seconds=60)
    time.sleep(0.3)
    # Assert
    assert threading.active_count() <= before + 1  # the site's own thread may still end


def test_a_redirect_that_leads_inside_is_refused(site):
    # Arrange
    path = "/away"
    # Act
    refused = pytest.raises(AddressRefused)
    # Assert
    with refused:
        _get(site, path)


@pytest.mark.parametrize(
    "url",
    ["http://", "http://a.example:99999/", "http://a.example/\r\nHost: b", "http://" + "a" * 9000, None, "ftp://a.example/"],
)
def test_what_is_no_address_is_refused(url):
    # Arrange
    given = url
    # Act
    refused = pytest.raises(AddressRefused)
    # Assert
    with refused:
        fetch_public(given)
