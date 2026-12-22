"""Handlers of the web operations (:mod:`scitex_web._rest`)."""

from __future__ import annotations

import json
import re
from pathlib import Path

try:
    from scitex_sdk.app.api_exec import ApiProblem
except ImportError as exc:
    raise ImportError(
        "scitex_web._rest needs scitex-sdk: pip install 'scitex-web[all]'"
    ) from exc

from .. import search, sources
from . import MAX_PART_CHARS, PART_CHARS

_SOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}")


#: The Django setting of a host that keeps its users' own keys: the dotted name
#: of a function that takes the asking user and returns their key, or "".
KEY_HOOK_SETTING = "SCITEX_WEB_SEARCH_KEY_HOOK"


def _own_key(call) -> str:
    """The asking user's own key, when the host keeps one."""
    try:
        from django.conf import settings
        from django.utils.module_loading import import_string
    except ImportError:
        return ""  # no Django host: the machine's own key
    hook = getattr(settings, KEY_HOOK_SETTING, "") if settings.configured else ""
    return str(import_string(hook)(call.caller.user) or "") if hook else ""


def create_search(call) -> dict:
    query = call.params["query"]
    try:
        rows = search.search(
            query,
            results=call.params.get("results") or 8,
            age=call.params.get("age") or "",
            key=_own_key(call),
        )
    except search.WebSearchNoKey as problem:
        raise ApiProblem(409, "web.search_key_missing", str(problem)) from None
    except search.WebSearchUnavailable as problem:
        raise ApiProblem(503, "web.search_unavailable", str(problem)) from None
    except search.WebSearchError as problem:
        raise ApiProblem(400, "web.invalid_search", str(problem)) from None
    return {"query": " ".join(query.split()), "results": rows}


def _part(call, text: str) -> dict:
    start = max(0, call.params.get("from_char") or 0)
    length = call.params.get("max_chars") or PART_CHARS
    end = start + min(max(1, length), MAX_PART_CHARS)
    return {
        "text": text[start:end],
        "from_char": start,
        "next_char": end if end < len(text) else None,
        "text_chars": len(text),
    }


def create_source(call) -> dict:
    try:
        page = sources.read_page(call.params["url"])
        kept = sources.keep(
            Path(call.project.root), page, call.params.get("quotes") or ()
        )
    except sources.WebSourceError as problem:
        raise ApiProblem(422, "web.page_unreadable", str(problem)) from None
    return {
        "id": kept.folder.rsplit("/", 1)[1],
        "folder": kept.folder,
        "new": kept.created,
        "source": kept.record,
        "quotes_not_found": list(kept.not_found),
        **_part(call, kept.text),
    }


def get_source(call) -> dict:
    missing = ApiProblem(404, "web.source_not_found", "no such source")
    name = call.id or ""
    if not _SOURCE_ID.fullmatch(name):
        raise missing
    root = Path(call.project.root).resolve()
    folder = root / sources.FOLDER / name
    files = (folder / sources.RECORD, folder / sources.TEXT)
    # A link must not show a file from outside the project.
    if not all(path.resolve().is_relative_to(root) for path in files):
        raise missing
    try:
        record = json.loads(files[0].read_text(encoding="utf-8"))
        text = files[1].read_text(encoding="utf-8")
    except (OSError, ValueError):
        raise missing from None
    return {
        "id": name,
        "folder": f"{sources.FOLDER}/{name}",
        "source": record,
        **_part(call, text),
    }


# EOF
