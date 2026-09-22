"""E2E: real scraping pipeline against an injected transport (PS-212).

Drives the real ``get_urls`` HTML parser with a hand-rolled ``http_get``
fake — real parsing, zero network (loopback-only by construction: no
socket is ever opened). ``download_images`` writes only under tmp dirs.
"""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = pytest.mark.e2e

from scitex_web import get_urls

PAGE = """<html><body>
<a href="/papers/2024_smith.pdf">paper</a>
<a href="https://external.example.org/other.pdf">external</a>
<a href="/about">about</a>
</body></html>"""


class _FakeResponse:
    """Minimal ``requests.Response`` surface ``get_urls`` consumes."""

    def __init__(self, text: str) -> None:
        self.text = text

    def raise_for_status(self) -> None:
        return None


def _fake_get(url: str, **kwargs: Any) -> _FakeResponse:
    return _FakeResponse(PAGE)


def test_pattern_filters_pdf_links() -> None:
    # Arrange
    url = "https://lab.example.edu/publications"
    # Act
    urls = get_urls(url, pattern=r"\.pdf$", http_get=_fake_get)
    # Assert
    assert urls == [
        "https://external.example.org/other.pdf",
        "https://lab.example.edu/papers/2024_smith.pdf",
    ]


def test_same_domain_drops_external() -> None:
    # Arrange
    url = "https://lab.example.edu/publications"
    # Act
    urls = get_urls(url, same_domain=True, http_get=_fake_get)
    # Assert
    assert urls == [
        "https://lab.example.edu/about",
        "https://lab.example.edu/papers/2024_smith.pdf",
    ]
