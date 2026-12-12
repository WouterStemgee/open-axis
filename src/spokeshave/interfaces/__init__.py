"""Interface calls between services: `INTERFACE_CALL` edges (SPEC §9.2.1).

An HTTP call whose URL path matches a route that a server elsewhere in the repository declares
becomes an `INTERFACE_CALL` edge from the calling module to the declaring module. Paths match
segment by segment, a parameter on either side matching any segment, and the methods must agree
where both are known. The edge is only made when every matching route is in one module: a call
that could reach two modules is ambiguous and gives no edge, so the graph never over-reports.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from spokeshave.datastores.source import Source, read
from spokeshave.dependencies import SourceModule
from spokeshave.dependencies.graph import INTERFACE_CALL, DependencyGraph, Reference
from spokeshave.interfaces import clients, servers
from spokeshave.interfaces.paths import matches
from spokeshave.interfaces.servers import Endpoint

# What a module must contain to declare a route, or to make a call, per language; other modules
# are not read.
_SERVER_HINTS = {
    "python": r"@\w+\.(?:route|get|post|put|delete|patch|api_route)\("
    r"|include_router|register_blueprint",
    "java": r"@(?:Get|Post|Put|Delete|Patch|Request)Mapping\b",
    "kotlin": r"@(?:Get|Post|Put|Delete|Patch|Request)Mapping\b",
    "javascript": r"\bexpress\b|\bRouter\(|@nestjs/",
    "typescript": r"\bexpress\b|\bRouter\(|@nestjs/",
    "csharp": r"\[\s*Http(?:Get|Post|Put|Delete|Patch)\b|\.Map(?:Get|Post|Put|Delete|Patch)\(",
    "go": r"\.(?:HandleFunc|Handle)\(|\.(?:GET|POST|PUT|DELETE|PATCH|Any)\(",
}
_CLIENT_HINTS = {
    "python": r"\b(?:requests|httpx|aiohttp)\b",
    "java": r"RestTemplate|\.uri\(|FeignClient",
    "kotlin": r"RestTemplate|\.uri\(|FeignClient",
    "javascript": r"\bfetch\(|\baxios\b|\bHttpClient\b",
    "typescript": r"\bfetch\(|\baxios\b|\bHttpClient\b",
    "csharp": r"\bHttpClient\b",
    "go": r"\bhttp\.(?:Get|Post|Head|NewRequest)",
}


def link(graph: DependencyGraph, modules: Iterable[SourceModule]) -> None:
    """Add an `INTERFACE_CALL` edge for every call that reaches routes of exactly one module.
    Modules that could make calls are only read when some module declares a route."""
    chosen = [module for module in modules if module.path in graph.modules]
    read_ones: dict[str, Source] = {}
    routes = servers.endpoints(_read(chosen, _SERVER_HINTS, read_ones))
    if not routes:
        return
    for made in clients.calls(_read(chosen, _CLIENT_HINTS, read_ones)):
        target = _target(made, routes)
        if target is not None:
            graph.add(made.module, Reference(made.line, target.module, target.line), INTERFACE_CALL)


def _read(
    modules: list[SourceModule], hints: dict[str, str], cache: dict[str, Source]
) -> list[Source]:
    """The modules whose language has a hint that their text contains, read once."""
    chosen = []
    for module in modules:
        hint = hints.get(module.language)
        if hint is None or not re.search(hint, module.text):
            continue
        if module.path not in cache:
            cache[module.path] = read(module)
        chosen.append(cache[module.path])
    return chosen


def _target(made: Endpoint, routes: list[Endpoint]) -> Endpoint | None:
    reached = [
        route
        for route in routes
        if matches(made.segments, route.segments)
        and (made.method is None or route.method is None or made.method == route.method)
    ]
    if len({route.module for route in reached}) != 1:
        return None
    # The route of that module that fits the call best: the most segments equal to the call's
    # (a parameter fits a parameter), then the first declared.
    return min(reached, key=lambda route: (-_agreement(made.segments, route.segments), route.line))


def _agreement(call: tuple[str, ...], route: tuple[str, ...]) -> int:
    return sum(left == right for left, right in zip(call, route, strict=True))
