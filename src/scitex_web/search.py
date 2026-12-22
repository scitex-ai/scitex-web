"""Search the web through a search service (Brave Search).

The service gets the words of the search and needs a key: the caller's own
(``key``), else ``SCITEX_WEB_BRAVE_API_KEY``, else the file named by
``SCITEX_WEB_BRAVE_API_KEY_FILE``. Without one, :func:`search` says so.

What comes back is a list of addresses with a title and an excerpt, for the
moment only: the service forbids storing its results. A page worth keeping is
read and kept from its own site (:mod:`scitex_web.sources`).
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path

ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SECONDS = (5, 15)
MAX_RESULTS = 20
#: The service takes at most this many characters and words.
MAX_QUERY_CHARS = 400
MAX_QUERY_WORDS = 50
#: Asked age of a page -> the service's own word.
AGES = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
KEY_ENV = "SCITEX_WEB_BRAVE_API_KEY"
KEY_FILE_ENV = "SCITEX_WEB_BRAVE_API_KEY_FILE"
ENDPOINT_ENV = "SCITEX_WEB_SEARCH_ENDPOINT"


class WebSearchError(ValueError):
    """Why nothing was searched, in words for the user."""


class WebSearchUnavailable(WebSearchError):
    """There is no search service, or it does not answer."""


class WebSearchNoKey(WebSearchUnavailable):
    """Neither the caller nor this machine has a key for the service."""


def configured_key() -> str:
    """This machine's key for the service; "" when there is none."""
    given = os.environ.get(KEY_ENV, "").strip()
    if given:
        return given
    path = os.environ.get(KEY_FILE_ENV, "")
    try:
        return Path(path).read_text(encoding="utf-8").strip() if path else ""
    except OSError:
        return ""


def is_set_up() -> bool:
    return bool(configured_key())


def checked_query(query: str) -> str:
    query = " ".join((query or "").split())
    if not query:
        raise WebSearchError("Say what to search for.")
    if len(query) > MAX_QUERY_CHARS or len(query.split()) > MAX_QUERY_WORDS:
        raise WebSearchError(
            f"The search is too long (at most {MAX_QUERY_CHARS} characters)."
        )
    return query


def _words(text: object) -> str:
    """Plain words of the service's text (it marks the found ones with tags)."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", str(text or ""))).split())


def search(
    query: str, *, results: int = 8, age: str = "", key: str = "", get=None
) -> list:
    """``[{title, url, site, date, excerpt}]`` for *query*, best first.

    ``key`` is the caller's own key for the service, instead of this machine's.
    ``get`` is ``requests.get``, given by tests.
    """
    import requests

    query, secret = checked_query(query), key or configured_key()
    if not secret:
        raise WebSearchNoKey("Web search needs a Brave Search API key.")
    if age and age not in AGES:
        raise WebSearchError(f"age is one of {', '.join(AGES)}.")
    results = min(max(1, results), MAX_RESULTS)
    japanese = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", query))
    params = {"q": query, "count": results, "text_decorations": "false"}
    if japanese:
        params.update(country="JP", search_lang="jp")
    if age:
        params["freshness"] = AGES[age]
    try:
        answer = (get or requests.get)(
            os.environ.get(ENDPOINT_ENV) or ENDPOINT,
            params=params,
            headers={"X-Subscription-Token": secret, "Accept": "application/json"},
            timeout=SECONDS,
            allow_redirects=False,
        )
        found = answer.json() if answer.status_code == 200 else None
    except (requests.RequestException, ValueError):
        found = None
    if not isinstance(found, dict):
        raise WebSearchUnavailable("The search service did not answer. Try again.")
    return _rows(found, results)


def _rows(found: dict, results: int) -> list:
    web = found.get("web")
    rows = []
    for item in (web.get("results") if isinstance(web, dict) else None) or ():
        url = item.get("url") if isinstance(item, dict) else None
        if not isinstance(url, str) or not url.startswith(("https://", "http://")):
            continue
        rows.append(
            {
                "title": _words(item.get("title"))[:300],
                "url": url[:2000],
                "site": _words((item.get("meta_url") or {}).get("hostname"))[:200],
                # As the service states it; "" when it does not.
                "date": _words(item.get("page_age"))[:40],
                "excerpt": _words(item.get("description"))[:600],
            }
        )
    return rows[:results]


# EOF
