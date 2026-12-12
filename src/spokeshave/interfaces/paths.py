"""Route and URL paths as comparable segments (SPEC §9.2.1).

A path becomes a tuple of lower-case segments, with `*` for a segment that holds a parameter or an
interpolation (`{id}`, `:id`, `<int:id>`, `${id}`, `%s`, `$id`). A URL loses its scheme, host,
query and fragment, and an interpolation it starts with (a base URL such as `{BASE}/orders`).
A URL on a host with a domain name (`https://api.example.com/...`) is outside the repository and
gives no path; so do empty paths and catch-all routes, which would match too much.
"""

from __future__ import annotations

import re

WILDCARD = "*"
_SCHEME_HOST = re.compile(r"^[a-zA-Z][\w+.-]*://(?P<host>[^/?#]*)")
_PLACEHOLDER = re.compile(r"[{}$%<>:*]|\[")
_LEADING_PLACEHOLDER = re.compile(r"^(?:\$?\{[^}]*\}|%[sdv]|\$\w+)")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")  # noqa: S104 - a host name to recognise
_INTERNAL_SUFFIXES = (".local", ".internal", ".svc", ".localhost", ".test")
_CATCH_ALL = re.compile(r"^(?:\*\w*|\{\*\w*\}|\{\w+\.\.\.\}|\*\*|<path:\w+>)$")

Segments = tuple[str, ...]


def route_segments(path: str) -> Segments | None:
    """The segments of a route a server declares; `None` for the root or a catch-all route."""
    parts = [part for part in path.strip().split("?")[0].split("/") if part]
    if not parts or any(_CATCH_ALL.match(part) for part in parts):
        return None
    return tuple(_segment(part) for part in parts)


def url_segments(url: str) -> Segments | None:
    """The segments of a URL a client calls; `None` when it leaves the repository or names
    nothing."""
    text = url.strip()
    host = _SCHEME_HOST.match(text)
    if host is not None:
        if _external(host.group("host")):
            return None
        text = text[host.end() :]
    else:
        leading = _LEADING_PLACEHOLDER.match(text)
        if leading is not None:
            text = text[leading.end() :]
    text = re.split(r"[?#]", text, maxsplit=1)[0]
    parts = [part for part in text.split("/") if part]
    return tuple(_segment(part) for part in parts) or None


def _external(host: str) -> bool:
    """A host with a domain name. Service names (`orders:8080`), loopback, placeholders and
    cluster-internal names (`orders.default.svc.cluster.local`) stay inside."""
    name = host.rsplit("@", 1)[-1].split(":", maxsplit=1)[0] if not host.startswith("[") else host
    if not name or name in _LOCAL_HOSTS or _PLACEHOLDER.search(name):
        return False
    return "." in name and not name.endswith(_INTERNAL_SUFFIXES)


def _segment(part: str) -> str:
    return WILDCARD if _PLACEHOLDER.search(part) else part.lower()


def matches(call: Segments, route: Segments) -> bool:
    """Whether a called path can reach a route: equal length, and every segment equal or a
    parameter on either side."""
    return len(call) == len(route) and all(
        left == right or WILDCARD in (left, right) for left, right in zip(call, route, strict=True)
    )
