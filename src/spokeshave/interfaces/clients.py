"""HTTP calls that modules in the repository make, per client library (SPEC §9.2.1).

Python `requests` and `httpx` (and their sessions and clients), JavaScript and TypeScript `fetch`,
`axios` (and instances from `axios.create`) and Angular's `HttpClient`, Java and Kotlin
`RestTemplate`, `WebClient` and Feign clients, C# `HttpClient`, and Go's `net/http`. A call
counts only when its URL is a string literal (an f-string, template or interpolated string
included) that contains a slash; a URL built by concatenation is left out.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from spokeshave.datastores.source import Source
from spokeshave.interfaces.paths import url_segments
from spokeshave.interfaces.servers import (
    Endpoint,
    code_matches,
    joined,
    line_at,
    spring_mappings,
)


def call(method: str | None, url: str, where: tuple[str, int], framework: str) -> Endpoint | None:
    if "/" not in url:
        return None
    segments = url_segments(url)
    if segments is None or all(segment == "*" for segment in segments):
        return None
    return Endpoint(method, segments, where[0], where[1], framework)


def _calls(
    source: Source, pattern: re.Pattern[str], framework: str, method_of: dict[str, str | None]
) -> Iterator[Endpoint]:
    """Calls matching a pattern with groups `verb` and `url`; the verb gives the method."""
    for found in code_matches(source, pattern):
        verb = found.group("verb")
        method = method_of.get(verb, verb.upper() if verb else None)
        made = call(
            method,
            found.group("url"),
            (source.path, line_at(source.code, found.start())),
            framework,
        )
        if made is not None:
            yield made


_LITERAL = r"(?P<q>\"\"\"|'''|[\"'`])(?P<url>.*?)(?P=q)"

# -- Python ------------------------------------------------------------------------------------

_PY_CLIENTS = re.compile(
    r"\b(\w+)\s*=\s*(?:await\s+)?(?:requests\.Session|httpx\.(?:Async)?Client|aiohttp\.ClientSession)\("
    r"|(?:requests\.Session|httpx\.(?:Async)?Client|aiohttp\.ClientSession)\([^)]*\)\s+as\s+(\w+)"
)


def python(source: Source) -> Iterator[Endpoint]:
    receivers = {"requests", "httpx"} | {
        name for found in code_matches(source, _PY_CLIENTS) for name in found.groups() if name
    }
    names = "|".join(sorted(receivers))
    pattern = re.compile(
        rf"\b(?:{names})\.(?P<verb>get|post|put|delete|patch)\(\s*[fFrRuU]{{0,2}}{_LITERAL}", re.S
    )
    yield from _calls(source, pattern, "python", {})


# -- JavaScript and TypeScript -----------------------------------------------------------------

_JS_FETCH = re.compile(rf"\bfetch\(\s*{_LITERAL}", re.S)
_JS_INSTANCES = re.compile(
    r"(?:const|let|var)\s+(\w+)\s*(?::[^=]*)?=\s*axios\.create\("
    r"|(?:private|public|protected|readonly)?\s*(?:readonly\s+)?(\w+)\s*:\s*HttpClient\b"
)


def scripts(source: Source) -> Iterator[Endpoint]:
    for found in code_matches(source, _JS_FETCH):
        window = source.code[found.end() : found.end() + 300].split("fetch(")[0]
        method = re.search(r"\bmethod\s*:\s*['\"`](\w+)['\"`]", window)
        where = (source.path, line_at(source.code, found.start()))
        made = call(
            method.group(1).upper() if method else "GET", found.group("url"), where, "fetch"
        )
        if made is not None:
            yield made
    receivers = {"axios"} | {
        name for found in code_matches(source, _JS_INSTANCES) for name in found.groups() if name
    }
    names = "|".join(sorted(re.escape(name) for name in receivers))
    pattern = re.compile(
        rf"\b(?:this\.)?(?:{names})\.(?P<verb>get|post|put|delete|patch)\s*(?:<[^>()]*>)?\(\s*{_LITERAL}",
        re.S,
    )
    yield from _calls(source, pattern, "http-client", {})


# -- Java and Kotlin ---------------------------------------------------------------------------

_REST_TEMPLATE = re.compile(
    r"\.(?P<verb>getForObject|getForEntity|postForObject|postForEntity|postForLocation|"
    r"patchForObject|exchange)\(\s*"
    + _LITERAL
    + r"|\b\w*(?:[Tt]emplate|[Rr]est\w*)\.(?P<verb2>put|delete)\(\s*(?P<q2>\")(?P<url2>[^\"]*)\""
)
_WEB_CLIENT = re.compile(rf"\.(?P<verb>get|post|put|delete|patch)\(\)\s*\.uri\(\s*{_LITERAL}", re.S)
_TEMPLATE_METHODS: dict[str, str | None] = {
    "getForObject": "GET",
    "getForEntity": "GET",
    "postForObject": "POST",
    "postForEntity": "POST",
    "postForLocation": "POST",
    "patchForObject": "PATCH",
    "exchange": None,
}


def jvm(source: Source) -> Iterator[Endpoint]:
    for found in code_matches(source, _REST_TEMPLATE):
        verb = found.group("verb") or found.group("verb2")
        url = found.group("url") if found.group("verb") else found.group("url2")
        method = _TEMPLATE_METHODS.get(verb, verb.upper())
        made = call(
            method, url, (source.path, line_at(source.code, found.start())), "rest-template"
        )
        if made is not None:
            yield made
    yield from _calls(source, _WEB_CLIENT, "web-client", {})
    yield from _feign(source)


_FEIGN_PATH = re.compile(r"@FeignClient\((?P<args>(?:[^()]|\([^()]*\))*)\)")


def _feign(source: Source) -> Iterator[Endpoint]:
    """A Feign client interface: its mappings are the calls it makes, under its `path`."""
    declared = _FEIGN_PATH.search(source.code)
    if declared is None:
        return
    base = re.search(r"\bpath\s*=\s*\"([^\"]*)\"", declared.group("args"))
    for mapping in spring_mappings(source):
        path = joined(base.group(1) if base else "", mapping.path)
        made = call(mapping.method, "/" + path, (source.path, mapping.line), "feign")
        if made is not None:
            yield made


# -- C# ----------------------------------------------------------------------------------------

_CS_CALL = re.compile(
    r"\.(?P<verb>Get|Post|Put|Delete|Patch)(?:Async|StringAsync|StreamAsync|ByteArrayAsync|"
    r"FromJsonAsync|AsJsonAsync)\s*(?:<[^>()]*>)?\(\s*\$?@?\"(?P<url>[^\"]*)\""
)


def csharp(source: Source) -> Iterator[Endpoint]:
    yield from _calls(source, _CS_CALL, "http-client", {})


# -- Go ----------------------------------------------------------------------------------------

_GO_CALL = re.compile(
    r"\bhttp\.(?P<verb>Get|Post|Head)\(\s*(?:fmt\.Sprintf\(\s*)?\"(?P<url>[^\"]*)\""
)
_GO_REQUEST = re.compile(
    r"\bhttp\.NewRequest(?:WithContext)?\((?:\s*\w+\s*,)?\s*(?:\"(?P<verb>\w+)\"|http\.Method(?P<named>\w+))"
    r"\s*,\s*(?:fmt\.Sprintf\(\s*)?\"(?P<url>[^\"]*)\""
)


def go(source: Source) -> Iterator[Endpoint]:
    yield from _calls(source, _GO_CALL, "net-http", {})
    for found in code_matches(source, _GO_REQUEST):
        method = (found.group("verb") or found.group("named") or "").upper() or None
        made = call(
            method,
            found.group("url"),
            (source.path, line_at(source.code, found.start())),
            "net-http",
        )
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
