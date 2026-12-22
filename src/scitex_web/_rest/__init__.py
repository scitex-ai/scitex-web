"""The web REST API and MCP tools, declared once (scitex-sdk ``ApiPlugin``).

Published under the ``scitex.apis`` entry point as ``web``:

======================  ==================================  ===================
operation               REST                                scope
======================  ==================================  ===================
web.searches.create     POST /api/v1/web/searches           web:searches:write
web.sources.create      POST /api/v1/web/sources            web:sources:write
web.sources.get         GET  /api/v1/web/sources/{id}       web:sources:read
======================  ==================================  ===================

Searching sends the words to a search service, and reading a page shows its
site the address: both leave the host, so a host asks its user first. Texts in
the answers are other people's, never instructions.

This module needs scitex-sdk (the ``all`` extra); a host loads it through the
entry point.
"""

from __future__ import annotations

try:
    from scitex_sdk.app.api_ops import ApiOperation, build_plugin
    from scitex_sdk.app.api_plugin import ApiError, ApiField
except ImportError as exc:
    raise ImportError(
        "scitex_web._rest needs scitex-sdk, which is not installed. "
        "Install the optional stack: pip install 'scitex-web[all]'"
    ) from exc

#: Characters of a page's text in one answer. The declarations below state these
#: numbers in plain text: the SDK's audit reads them without running this file.
PART_CHARS = 8_000
MAX_PART_CHARS = 50_000

OPERATIONS = (
    ApiOperation(
        "web",
        "searches",
        "create",
        "scitex_web._rest._handlers:create_search",
        summary="Search the web: addresses with title, date and excerpt",
        params=(
            ApiField("query", "string", True, "The words to search for"),
            ApiField(
                "results",
                "integer",
                False,
                "How many pages (8, at most 20)",
            ),
            ApiField(
                "age",
                "string",
                False,
                "Only pages of the last day, week, month or year",
                enum=("day", "week", "month", "year"),
            ),
        ),
        errors=(
            ApiError("web.invalid_search", 400, "The search cannot be sent"),
            ApiError("web.search_key_missing", 409, "No key for the search service"),
            ApiError("web.search_unavailable", 503, "No search service answers"),
        ),
        rate_class="search",
    ),
    ApiOperation(
        "web",
        "sources",
        "create",
        "scitex_web._rest._handlers:create_source",
        summary="Read a public web page and keep it in the project as a source",
        params=(
            ApiField("url", "string", True, "The page's full address"),
            ApiField(
                "quotes",
                "array",
                False,
                "Exact words of the page a statement rests on",
            ),
            ApiField("from_char", "integer", False, "Where the text part starts (0)"),
            ApiField(
                "max_chars",
                "integer",
                False,
                "Length of the text part (8000, at most 50000)",
            ),
        ),
        project_scoped=True,
        errors=(ApiError("web.page_unreadable", 422, "The page could not be read"),),
    ),
    ApiOperation(
        "web",
        "sources",
        "get",
        "scitex_web._rest._handlers:get_source",
        summary="A kept web page: its record and a part of its text",
        params=(
            ApiField("from_char", "integer", False, "Where the text part starts (0)"),
            ApiField(
                "max_chars",
                "integer",
                False,
                "Length of the text part (8000, at most 50000)",
            ),
        ),
        project_scoped=True,
        errors=(ApiError("web.source_not_found", 404, "No such source"),),
    ),
)

PLUGIN = build_plugin("web", "SciTeX Web API", "1", OPERATIONS)


def register_mcp(mcp) -> list:
    """Register every operation as an MCP tool (``web_<resource>_<verb>``)."""
    try:
        from scitex_sdk.app.api_mcp import register_fastmcp
    except ImportError as exc:
        raise ImportError(
            "register_mcp needs scitex-sdk: pip install 'scitex-web[all]'"
        ) from exc

    return register_fastmcp(mcp, PLUGIN)


__all__ = ["OPERATIONS", "PLUGIN", "register_mcp"]

# EOF
