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

from spokeshave.datastores.source import read
from spokeshave.dependencies import SourceModule
from spokeshave.dependencies.graph import INTERFACE_CALL, DependencyGraph, Reference
from spokeshave.interfaces import clients, servers
from spokeshave.interfaces.paths import matches
from spokeshave.interfaces.servers import Endpoint

_HINTS = re.compile(
    r"Mapping\b|\.route\(|\.(?:get|post|put|delete|patch)\(|express|Router|@nestjs/|\[Http|"
    r"\.Map(?:Get|Post|Put|Delete|Patch)\(|HandleFunc|\.Handle\(|\.(?:GET|POST|PUT|DELETE|PATCH|Any)\(|"
    r"fetch\(|axios|HttpClient|RestTemplate|WebClient|FeignClient|ForObject|ForEntity|"
    r"(?:Get|Post|Put|Delete|Patch)\w*Async|http\.(?:Get|Post|Head|NewRequest)"
)


def link(graph: DependencyGraph, modules: Iterable[SourceModule]) -> None:
    """Add an `INTERFACE_CALL` edge for every call that reaches routes of exactly one module."""
    sources = [
        read(module)
        for module in modules
        if module.path in graph.modules and _HINTS.search(module.text)
    ]
    routes = servers.endpoints(sources)
    if not routes:
        return
    for made in clients.calls(sources):
        target = _target(made, routes)
        if target is not None:
            graph.add(made.module, Reference(made.line, target.module, target.line), INTERFACE_CALL)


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
