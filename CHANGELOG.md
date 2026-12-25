# Changelog

All notable changes to `scitex-web` are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.1] - 2026-12-25

### Fixed

- `fetch_public(seconds=...)` ends in time also when a server sends its answer byte
  by byte. The time was looked at only after a whole block of the answer. It counts
  for the redirects and the headers as well. Reading a web page as a source ends
  after its 60 seconds the same way.
- `is_public_address` accepts an IPv6 address only from the range that is routed on
  the internet, and none that carries an IPv4 address.

### Added

- `fetch_public_url(seconds=...)` for a body the caller reads itself, and
  `out_of_time(response)`. Closing the response closes its session, too.

## [0.3.0] - 2026-12-25

### Added

- `scitex_web.public_fetch`: fetch an address that somebody else names, from the
  public internet only. `fetch_public` reads a whole answer within a size and a
  time, `fetch_public_url` gives the open response, and `public_addresses` is for
  other protocols such as SSH. It was a private module until now.

### Fixed

- Reading a web page as a source uses neither the proxy nor the `.netrc` of the
  machine. A proxy connects in our place, so the check of the address would not
  hold, and a stored password belongs to no page that somebody else names.
- Running the tests no longer writes a `.pth` file into the site-packages of the
  environment. That file stayed there afterwards, and every start of Python printed
  an error where `coverage` was not installed. Child processes are now measured by
  coverage's own setting in `pyproject.toml`.

## [0.2.2] - 2026-12-22

### Changed

- The operation `web.searches.create` takes the words as `q`, as every other
  SciTeX operation does, no longer as `query`. `search_web(query)` in Python is
  unchanged.

## [0.2.1] - 2026-12-22

The first published release of the changes below: 0.2.0 was tagged, but its
release workflow no longer worked. The package itself is unchanged.

## [0.2.0] - 2026-12-22

### Added

- `read_page(url)` reads one public web page (HTML, plain text or PDF), and
  `keep_page(root, page, quotes)` keeps it under `data/web-sources/`: the page as
  fetched, its text, and `source.json` with the place of each quoted passage.
- `search_web(query)` searches the web through Brave Search. It needs a key:
  the caller's own, or `SCITEX_WEB_BRAVE_API_KEY` (or the file named by
  `SCITEX_WEB_BRAVE_API_KEY_FILE`).
- The operations `web.searches.create`, `web.sources.create` and
  `web.sources.get` under the `scitex.apis` entry point (extra `api`): one
  declaration for the REST API and the MCP tools of a SciTeX host.
- Addresses are fetched from the public internet only, checked on every redirect.

## [0.1.1]

- Initial CHANGELOG entry — see git log for prior history.
