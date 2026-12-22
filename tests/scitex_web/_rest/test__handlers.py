"""The web operations over HTTP, as a SciTeX host serves them, and as tools.

Real pieces: the SDK's own server side with a real project folder, and a local
HTTP server standing in for the search service.
"""

import http.server
import json
import re
import threading
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

pytest.importorskip("scitex_sdk.app.api_ops")
from scitex_sdk.app.api_exec import ApiProblem  # noqa: E402

from scitex_web import search, sources  # noqa: E402
from scitex_web._rest import (  # noqa: E402
    MAX_PART_CHARS,
    OPERATIONS,
    PART_CHARS,
    PLUGIN,
    _handlers,
)

FOUND = {
    "web": {
        "results": [
            {
                "title": "Prices <strong>rose</strong> &amp; rose",
                "url": "https://stats.example/prices",
                "description": "Up <strong>2.5%</strong> in November.",
                "page_age": "2026-12-18T00:00:00",
                "meta_url": {"hostname": "stats.example"},
            },
            {"title": "no address"},
            {"title": "script", "url": "javascript:alert(1)"},
        ]
    }
}


def _call(root=None, id=None, **params):
    return SimpleNamespace(params=params, id=id, project=SimpleNamespace(root=root))


def _problem(handler, call):
    """The problem *handler* answers *call* with, or None when it answers."""
    try:
        handler(call)
    except ApiProblem as problem:
        return problem
    return None


@pytest.fixture
def environment():
    """Set environment variables for one test."""
    import os

    before = dict(os.environ)
    yield os.environ
    os.environ.clear()
    os.environ.update(before)


@pytest.fixture
def service(tmp_path, environment):
    state = {"asked": [], "status": 200, "answer": json.dumps(FOUND).encode()}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            state["asked"].append((self.headers["X-Subscription-Token"], asked))
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(state["answer"])))
            self.end_headers()
            self.wfile.write(state["answer"])

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    key = tmp_path / "search.key"
    key.write_text("test-key\n")
    environment.pop(search.KEY_ENV, None)
    environment[search.KEY_FILE_ENV] = str(key)
    environment[search.ENDPOINT_ENV] = f"http://127.0.0.1:{server.server_port}/"
    yield state
    server.shutdown()
    server.server_close()


def test_the_operations_have_the_agreed_names():
    # Arrange
    operations = OPERATIONS
    # Act
    names = {op.operation_id for op in operations}
    # Assert
    assert names == {"web.searches.create", "web.sources.create", "web.sources.get"}


def _field(operation, name):
    found = next(op for op in OPERATIONS if op.operation_id == operation)
    return next(field for field in found.params if field.name == name)


def test_the_declared_ages_are_the_ones_the_search_knows():
    # Arrange
    field = _field("web.searches.create", "age")
    # Act
    declared = tuple(field.enum)
    # Assert
    assert declared == tuple(search.AGES)


@pytest.mark.parametrize(
    "operation, name, numbers",
    [
        ("web.searches.create", "results", (8, search.MAX_RESULTS)),
        ("web.sources.create", "max_chars", (PART_CHARS, MAX_PART_CHARS)),
        ("web.sources.get", "max_chars", (PART_CHARS, MAX_PART_CHARS)),
    ],
)
def test_the_stated_numbers_are_the_real_ones(operation, name, numbers):
    # Arrange
    field = _field(operation, name)
    # Act
    stated = tuple(int(n) for n in re.findall(r"\d+", field.description))
    # Assert
    assert stated == numbers


def test_the_plugin_serves_every_operation():
    # Arrange
    plugin = PLUGIN
    # Act
    routes = len(plugin.routes)
    # Assert
    assert routes == len(OPERATIONS)


def test_a_search_answers_with_plain_rows(service):
    # Arrange
    call = _call(query="消費者物価 11月")
    # Act
    answer = _handlers.create_search(call)
    # Assert
    assert answer["results"] == [
        {
            "title": "Prices rose & rose",
            "url": "https://stats.example/prices",
            "site": "stats.example",
            "date": "2026-12-18T00:00:00",
            "excerpt": "Up 2.5% in November.",
        }
    ]


def test_the_service_gets_the_words_and_the_key(service):
    # Arrange
    call = _call(query="消費者物価  11月", age="month")
    # Act
    _handlers.create_search(call)
    # Assert
    token, asked = service["asked"][0]
    assert (token, asked["q"], asked["search_lang"], asked["freshness"]) == (
        "test-key",
        "消費者物価 11月",
        "jp",
        "pm",
    )


@pytest.mark.parametrize("query", ["", "   ", "a" * 401, "a " * 51])
def test_a_search_that_cannot_be_sent_is_a_400(service, query):
    # Arrange
    call = _call(query=query)
    # Act
    refused = _problem(_handlers.create_search, call)
    # Assert
    assert (refused.status, service["asked"]) == (400, [])


@pytest.mark.parametrize("status, answer", [(500, b""), (429, b"{}"), (200, b"<html>")])
def test_a_service_that_fails_is_a_503(service, status, answer):
    # Arrange
    service.update(status=status, answer=answer)
    # Act
    refused = _problem(_handlers.create_search, _call(query="x"))
    # Assert
    assert refused.status == 503


def test_a_key_in_the_environment_is_used_before_the_file(service, environment):
    # Arrange
    environment[search.KEY_ENV] = "environment-key"
    # Act
    _handlers.create_search(_call(query="x"))
    # Assert
    assert service["asked"][0][0] == "environment-key"


def key_of(user) -> str:
    """A host's lookup of its user's own key (named by the setting below)."""
    return f"key-of-{user}"


def test_the_users_own_key_is_used_first(service):
    # Arrange
    django = pytest.importorskip("django")
    from django.conf import settings
    from django.test import override_settings

    if not settings.configured:
        settings.configure()
        django.setup()
    call = _call(query="x")
    call.caller = SimpleNamespace(user="alice")
    # Act
    with override_settings(SCITEX_WEB_SEARCH_KEY_HOOK=f"{__name__}.key_of"):
        _handlers.create_search(call)
    # Assert
    assert service["asked"][0][0] == "key-of-alice"


def test_without_a_key_nothing_is_searched(service, environment):
    # Arrange
    environment.pop(search.KEY_FILE_ENV)
    # Act
    refused = _problem(_handlers.create_search, _call(query="x"))
    # Assert
    assert (refused.status, service["asked"]) == (409, [])


@pytest.fixture
def kept(tmp_path):
    """``(project folder, source id)`` of one kept page of 13,000 characters."""
    page = sources.Page(
        url="https://stats.example/prices",
        final_url="https://stats.example/prices",
        content_type="text/html",
        body=b"<p>x</p>",
        text="Prices rose. " * 1000,
        retrieved_at="2026-12-22T00:00:00Z",
    )
    return tmp_path, sources.keep(tmp_path, page).folder.rsplit("/", 1)[1]


def test_a_kept_page_is_read_in_parts(kept):
    # Arrange
    root, name = kept
    # Act
    answer = _handlers.get_source(_call(root, name, from_char=100, max_chars=50))
    # Assert
    assert (len(answer["text"]), answer["next_char"], answer["text_chars"]) == (
        50,
        150,
        13000,
    )


@pytest.mark.parametrize("name", ["none", "..", ".hidden", "../../etc", "", None])
def test_a_source_that_is_not_there_is_a_404(kept, name):
    # Arrange
    root, _name = kept
    # Act
    refused = _problem(_handlers.get_source, _call(root, name))
    # Assert
    assert refused.status == 404


def test_a_link_does_not_show_a_file_from_outside(kept, tmp_path_factory):
    # Arrange
    root, name = kept
    secret = tmp_path_factory.mktemp("outside") / "secret.txt"
    secret.write_text("PRIVATE")
    text = root / sources.FOLDER / name / sources.TEXT
    text.unlink()
    text.symlink_to(secret)
    # Act
    refused = _problem(_handlers.get_source, _call(root, name))
    # Assert
    assert refused.status == 404


def test_an_address_inside_the_network_is_refused(tmp_path):
    # Arrange
    call = _call(tmp_path, url="http://127.0.0.1/")
    # Act
    refused = _problem(_handlers.create_source, call)
    # Assert
    assert (refused.status, list(tmp_path.iterdir())) == (422, [])
