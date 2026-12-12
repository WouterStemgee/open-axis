"""HTTP calls that modules in the repository make, per client library (SPEC §9.2.1).

Python `requests` and `httpx` (and their sessions and clients), JavaScript and TypeScript `fetch`,
`axios` (and instances from `axios.create`) and Angular's `HttpClient`, Java and Kotlin
`RestTemplate`, `WebClient` and Feign clients, C# `HttpClient`, and Go's `net/http`. A call
counts only when its URL is a string literal (an f-string, template or interpolated string
included) that contains a slash and is not part of a concatenation, on a receiver of the client
library's type. A URL that starts with a constant of the same file (`f"{BASE}/orders"`) is read
with that constant's value, so a base URL on another domain leaves the repository.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from spokeshave.datastores.source import Source, closing
from spokeshave.interfaces.paths import url_segments
from spokeshave.interfaces.servers import (
    Endpoint,
    code_matches,
    joined,
    line_at,
    skip_space,
    spring_mappings,
)

_BASE = re.compile(r"^(?:\$\{(\w+)\}|\{(\w+)\}|\$(\w+))")


def call(
    source: Source, method: str | None, found: re.Match[str], framework: str
) -> Endpoint | None:
    """A call whose URL literal is group `url` of a match ending at the literal."""
    url = found.group("url")
    if "/" not in url or _concatenated(source, found.end()):
        return None
    segments = url_segments(_with_base(source, url))
    if segments is None or all(segment == "*" for segment in segments):
        return None
    return Endpoint(method, segments, source.path, line_at(source.code, found.start()), framework)


def _concatenated(source: Source, end: int) -> bool:
    """Whether the literal ending at `end` is followed by `+` (a URL built by concatenation)."""
    index = skip_space(source.bare, end)
    return index < len(source.bare) and source.bare[index] == "+"


def _with_base(source: Source, url: str) -> str:
    """A URL whose leading interpolation names a constant of the file, with its value."""
    leading = _BASE.match(url)
    if leading is None:
        return url
    name = next(group for group in leading.groups() if group)
    value = re.search(
        rf"^\s*(?:(?:const|val|var|let|static|final|private|public|readonly)\s+)*"
        rf"(?:\w+\s+)?{re.escape(name)}\s*(?::[^=\n]*)?=\s*[\"'`]([^\"'`]+)[\"'`]",
        source.code,
        re.M,
    )
    return url if value is None else value.group(1) + url[leading.end() :]


_LITERAL = r"(?P<q>\"\"\"|'''|[\"'`])(?P<url>.*?)(?P=q)"


def _receivers(source: Source, patterns: tuple[re.Pattern[str], ...]) -> set[str]:
    return {
        name
        for pattern in patterns
        for found in code_matches(source, pattern)
        for name in found.groups()
        if name
    }


def _calls(
    source: Source, pattern: re.Pattern[str], framework: str, methods: dict[str, str | None]
) -> Iterator[Endpoint]:
    """Calls matching a pattern with groups `verb` and `url`; the verb gives the method."""
    for found in code_matches(source, pattern):
        verb = found.group("verb")
        made = call(source, methods.get(verb, verb.upper()), found, framework)
        if made is not None:
            yield made


def _names(names: set[str]) -> str:
    return "|".join(sorted(re.escape(name) for name in names))


# -- Python ------------------------------------------------------------------------------------

_PY_CLIENTS = (
    re.compile(
        r"\b(\w+)\s*=\s*(?:await\s+)?(?:requests\.Session|httpx\.(?:Async)?Client|"
        r"aiohttp\.ClientSession)\("
    ),
    re.compile(
        r"(?:requests\.Session|httpx\.(?:Async)?Client|aiohttp\.ClientSession)\([^)]*\)\s+as\s+(\w+)"
    ),
)


def python(source: Source) -> Iterator[Endpoint]:
    receivers = {"requests", "httpx"} | _receivers(source, _PY_CLIENTS)
    pattern = re.compile(
        rf"\b(?:{_names(receivers)})\.(?P<verb>get|post|put|delete|patch)\(\s*[fFrRuU]{{0,2}}"
        + _LITERAL,
        re.S,
    )
    yield from _calls(source, pattern, "python", {})


# -- JavaScript and TypeScript -----------------------------------------------------------------

_JS_FETCH = re.compile(rf"\bfetch\(\s*{_LITERAL}", re.S)
_JS_CLIENTS = (
    re.compile(r"(?:const|let|var)\s+(\w+)\s*(?::[^=]*)?=\s*axios\.create\("),
    re.compile(r"\b(\w+)\s*:\s*HttpClient\b"),
)


def scripts(source: Source) -> Iterator[Endpoint]:
    for found in code_matches(source, _JS_FETCH):
        opening = source.bare.find("(", found.start())
        options = source.code[found.end() : closing(source.bare, opening)]
        method = re.search(r"\bmethod\s*:\s*['\"`](\w+)['\"`]", options)
        made = call(source, method.group(1).upper() if method else "GET", found, "fetch")
        if made is not None:
            yield made
    receivers = {"axios"} | _receivers(source, _JS_CLIENTS)
    pattern = re.compile(
        rf"\b(?:this\.)?(?:{_names(receivers)})\.(?P<verb>get|post|put|delete|patch)\s*"
        rf"(?:<[^>()]*>)?\(\s*{_LITERAL}",
        re.S,
    )
    yield from _calls(source, pattern, "http-client", {})


# -- Java and Kotlin ---------------------------------------------------------------------------

_TEMPLATES = (
    re.compile(r"\bRestTemplate\s+(\w+)"),
    re.compile(r"\b(\w+)\s*:\s*RestTemplate\b"),
    re.compile(r"\b(\w+)\s*=\s*(?:new\s+)?RestTemplate\("),
)
_TEMPLATE_METHODS: dict[str, str | None] = {
    "getForObject": "GET",
    "getForEntity": "GET",
    "postForObject": "POST",
    "postForEntity": "POST",
    "postForLocation": "POST",
    "patchForObject": "PATCH",
    "put": "PUT",
    "delete": "DELETE",
    "exchange": None,
}
_WEB_CLIENT = re.compile(rf"\.(?P<verb>get|post|put|delete|patch)\(\)\s*\.uri\(\s*{_LITERAL}", re.S)


def jvm(source: Source) -> Iterator[Endpoint]:
    templates = _receivers(source, _TEMPLATES)
    if templates:
        pattern = re.compile(
            rf"\b(?:this\.)?(?:{_names(templates)})\.(?P<verb>{'|'.join(_TEMPLATE_METHODS)})"
            rf"\(\s*{_LITERAL}",
            re.S,
        )
        yield from _calls(source, pattern, "rest-template", _TEMPLATE_METHODS)
    yield from _calls(source, _WEB_CLIENT, "web-client", {})
    yield from _feign(source)


_FEIGN = re.compile(r"@FeignClient\s*\(")


def _feign(source: Source) -> Iterator[Endpoint]:
    """A Feign client interface: its mappings are the calls it makes, under its `path`. A client
    with a `url` on another domain calls outside the repository."""
    declared = next(code_matches(source, _FEIGN), None)
    if declared is None:
        return
    opening = declared.end() - 1
    args = source.code[opening + 1 : closing(source.bare, opening)]
    url = re.search(r"\burl\s*=\s*\"([^\"]*)\"", args)
    if url is not None and url_segments(url.group(1) + "/x") is None:
        return
    base = re.search(r"\bpath\s*=\s*\"([^\"]*)\"", args)
    for mapping in spring_mappings(source):
        segments = url_segments("/" + joined(base.group(1) if base else "", mapping.path))
        if segments is not None and not all(segment == "*" for segment in segments):
            yield Endpoint(mapping.method, segments, source.path, mapping.line, "feign")


# -- C# ----------------------------------------------------------------------------------------

_CS_CLIENTS = (
    re.compile(r"\bHttpClient\s+(\w+)"),
    re.compile(r"\b(\w+)\s*=\s*(?:new\s+HttpClient\(|\w+\.CreateClient\()"),
)


def csharp(source: Source) -> Iterator[Endpoint]:
    receivers = _receivers(source, _CS_CLIENTS)
    if not receivers:
        return
    pattern = re.compile(
        rf"\b(?:this\.)?(?:{_names(receivers)})\.(?P<verb>Get|Post|Put|Delete|Patch)"
        r"(?:Async|StringAsync|StreamAsync|ByteArrayAsync|FromJsonAsync|AsJsonAsync)\s*"
        r"(?:<[^>()]*>)?\(\s*\$?@?(?P<q>\")(?P<url>[^\"]*)\""
    )
    yield from _calls(source, pattern, "http-client", {})


# -- Go ----------------------------------------------------------------------------------------

_GO_CALL = re.compile(
    r"\bhttp\.(?P<verb>Get|Post|Head)\(\s*(?:fmt\.Sprintf\(\s*)?(?P<q>\")(?P<url>[^\"]*)\""
)
_GO_REQUEST = re.compile(
    r"\bhttp\.NewRequest(?:WithContext)?\((?:\s*\w+\s*,)?\s*"
    r"(?:\"(?P<verb>\w+)\"|http\.Method(?P<named>\w+))\s*,\s*(?:fmt\.Sprintf\(\s*)?"
    r"(?P<q>\")(?P<url>[^\"]*)\""
)


def go(source: Source) -> Iterator[Endpoint]:
    yield from _calls(source, _GO_CALL, "net-http", {})
    for found in code_matches(source, _GO_REQUEST):
        method = (found.group("verb") or found.group("named") or "").upper() or None
        made = call(source, method, found, "net-http")
        if made is not None:
            yield made


# -- all clients -------------------------------------------------------------------------------

_READERS = {
    "python": python,
    "javascript": scripts,
    "typescript": scripts,
    "java": jvm,
    "kotlin": jvm,
    "csharp": csharp,
    "go": go,
}


def calls(sources: list[Source]) -> list[Endpoint]:
    """Every HTTP call the repository's modules make with a literal URL."""
    found = [
        made
        for source in sources
        if source.language in _READERS
        for made in _READERS[source.language](source)
    ]
    return sorted(
        found, key=lambda made: (made.module, made.line, made.segments, made.method or "")
    )
