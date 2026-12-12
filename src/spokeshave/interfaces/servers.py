"""HTTP routes that servers in the repository declare, per framework (SPEC §9.2.1).

Spring (`@GetMapping` and friends, with the class's `@RequestMapping` prefix), Flask and FastAPI
(route decorators, with a `Blueprint` or `APIRouter` prefix), Express (routes on `express()` apps,
and on routers mounted with `app.use("/prefix", router)`), NestJS (`@Controller` and `@Get`, with
`setGlobalPrefix`), ASP.NET Core (`[Route]` and `[HttpGet]`, minimal `MapGet`), and Go
(`HandleFunc`, gin and echo routes with their groups). Declarations are read from code with
comments blanked; nothing is run.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from spokeshave.datastores.source import Source
from spokeshave.interfaces.paths import Segments, route_segments

METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH")


@dataclass(frozen=True)
class Endpoint:
    """A route a module declares, or a URL a module calls: method (`None` for any), path
    segments, and where."""

    method: str | None
    segments: Segments
    module: str
    line: int
    framework: str


def line_at(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


def joined(*parts: str) -> str:
    return "/".join(part.strip("/") for part in parts if part.strip("/"))


def code_matches(source: Source, pattern: re.Pattern[str]) -> Iterator[re.Match[str]]:
    """Matches that start in code: not in a comment, and not inside a string literal."""
    return (found for found in pattern.finditer(source.code) if source.in_code(found.start()))


def endpoint(
    method: str | None, path: str, where: tuple[str, int], framework: str
) -> Endpoint | None:
    segments = route_segments(path)
    if segments is None or all(segment == "*" for segment in segments):
        return None  # the root, a catch-all, or only parameters: it would match too much
    return Endpoint(method, segments, where[0], where[1], framework)


# -- Spring (Java, Kotlin) ---------------------------------------------------------------------

_ARGS = r"(?:\s*\((?P<args>(?:[^()]|\([^()]*\))*)\))?"
_SPRING = re.compile(rf"@(?P<kind>Get|Post|Put|Delete|Patch|Request)Mapping\b{_ARGS}")
_DECLARATION = re.compile(
    r"(?:\s*@[\w.]+(?:\s*\((?:[^()]|\([^()]*\))*\))?)*\s*"
    r"(?:(?:public|private|protected|abstract|final|open|data|internal|sealed|static)\s+)*(\w+)"
)
_CLASS_WORDS = ("class", "interface", "object")


@dataclass(frozen=True)
class Mapping:
    """One Spring request mapping on a method: its method, full path and line."""

    method: str | None
    path: str
    line: int


def spring_mappings(source: Source) -> Iterator[Mapping]:
    """The method mappings of a file, each joined with its class's `@RequestMapping` paths."""
    code, prefixes = source.code, [""]
    for found in code_matches(source, _SPRING):
        paths = _spring_paths(found.group("args"))
        following = _DECLARATION.match(code, found.end())
        if following is not None and following.group(1) in _CLASS_WORDS:
            prefixes = paths
            continue
        method = _spring_method(found.group("kind"), found.group("args") or "")
        for prefix in prefixes:
            for path in paths:
                yield Mapping(method, joined(prefix, path), line_at(code, found.start()))


def _spring_paths(args: str | None) -> list[str]:
    if not args:
        return [""]
    keyed = re.search(r"\b(?:value|path)\s*=\s*(\{[^}]*\}|\[[^\]]*\]|\"[^\"]*\")", args)
    first = re.match(r"\s*(\{[^}]*\}|\[[^\]]*\]|\"[^\"]*\")", args)
    chosen = keyed or first
    return re.findall(r'"([^"]*)"', chosen.group(1)) if chosen else [""]


def _spring_method(kind: str, args: str) -> str | None:
    if kind != "Request":
        return kind.upper()
    found = re.search(
        r"\bmethod\s*=\s*[\[{]?\s*(?:RequestMethod\.)?(GET|POST|PUT|DELETE|PATCH)", args
    )
    return found.group(1) if found else None


def spring(source: Source) -> Iterator[Endpoint]:
    if "@FeignClient" in source.code:
        return  # a Feign client declares the calls it makes, not routes (see clients)
    for mapping in spring_mappings(source):
        found = endpoint(mapping.method, mapping.path, (source.path, mapping.line), "spring")
        if found is not None:
            yield found


# -- Flask and FastAPI (Python) ----------------------------------------------------------------

_PY_PREFIX = re.compile(
    r"^(?P<var>\w+)\s*(?::[^=\n]*)?=\s*(?:\w+\.)*(?:Blueprint|APIRouter)\((?P<args>[^)]*)\)", re.M
)
_PY_ROUTE = re.compile(
    r"@(?P<obj>\w+)\.(?P<verb>route|get|post|put|delete|patch|api_route)\(\s*"
    r"(?P<q>[\"'])(?P<path>/[^\"']*)(?P=q)(?P<rest>[^)]*)\)"
)


def python(source: Source) -> Iterator[Endpoint]:
    prefixes = {
        found.group("var"): _keyword(r"(?:url_prefix|prefix)", found.group("args")) or ""
        for found in code_matches(source, _PY_PREFIX)
    }
    for found in code_matches(source, _PY_ROUTE):
        path = joined(prefixes.get(found.group("obj"), ""), found.group("path"))
        where = (source.path, line_at(source.code, found.start()))
        for method in _python_methods(found.group("verb"), found.group("rest")):
            route = endpoint(method, path, where, "python")
            if route is not None:
                yield route


def _keyword(name: str, args: str) -> str | None:
    found = re.search(rf"\b{name}\s*=\s*[\"']([^\"']*)[\"']", args)
    return found.group(1) if found else None


def _python_methods(verb: str, rest: str) -> list[str | None]:
    if verb not in ("route", "api_route"):
        return [verb.upper()]
    listed = re.search(r"\bmethods\s*=\s*[\[(]([^\])]*)[\])]", rest)
    if listed is None:
        return ["GET"] if verb == "route" else [None]
    return [method.upper() for method in re.findall(r"[\"'](\w+)[\"']", listed.group(1))]


# -- Express and NestJS (JavaScript, TypeScript) -----------------------------------------------

_JS_APP = re.compile(
    r"(?:const|let|var)\s+(\w+)\s*(?::[^=]*)?=\s*(?P<kind>express\s*\(\s*\)|(?:express\.)?Router\s*\()"
)
_JS_ROUTE = re.compile(
    r"\b(?P<obj>\w+)\.(?P<verb>get|post|put|delete|patch|all)\(\s*(?P<q>['\"`])(?P<path>/[^'\"`]*)(?P=q)"
)
_JS_MOUNT = re.compile(
    r"\.use\(\s*(?P<q>['\"`])(?P<path>/[^'\"`]*)(?P=q)\s*,\s*(?P<name>\w+)\s*[,)]"
)
_JS_IMPORT = re.compile(
    r"import\s+(?P<a>\w+)\s+from\s+['\"](?P<f>\.[^'\"]+)['\"]"
    r"|(?:const|let|var)\s+(?P<b>\w+)\s*=\s*require\(\s*['\"](?P<g>\.[^'\"]+)['\"]\s*\)"
)
_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")


def express(sources: list[Source]) -> Iterator[Endpoint]:
    """Routes on `express()` apps, and on routers in files that some `app.use("/prefix", x)`
    mounts; routes on a router nobody mounts are left out, as their full path is unknown."""
    mounts = _mounts(sources)
    for source in sources:
        apps = {
            found.group(1): "Router" not in found.group("kind")
            for found in code_matches(source, _JS_APP)
        }
        for found in code_matches(source, _JS_ROUTE):
            name = found.group("obj")
            if name not in apps:
                continue
            prefixes = (
                [""]
                if apps[name]
                else mounts.get((source.path, name), []) + mounts.get((source.path, ""), [])
            )
            method = None if found.group("verb") == "all" else found.group("verb").upper()
            where = (source.path, line_at(source.code, found.start()))
            for prefix in prefixes:
                route = endpoint(method, joined(prefix, found.group("path")), where, "express")
                if route is not None:
                    yield route


def _mounts(sources: list[Source]) -> dict[tuple[str, str], list[str]]:
    """Mount prefixes per (module, router variable); an imported router is keyed by its module
    with an empty variable, since a router module exports one router."""
    known = {source.path for source in sources}
    found: dict[tuple[str, str], list[str]] = defaultdict(list)
    for source in sources:
        imports = {
            match.group("a") or match.group("b"): match.group("f") or match.group("g")
            for match in code_matches(source, _JS_IMPORT)
        }
        for mount in code_matches(source, _JS_MOUNT):
            name, prefix = mount.group("name"), mount.group("path")
            if name in imports:
                target = _resolve(source.path, imports[name], known)
                if target is not None:
                    found[(target, "")].append(prefix)
            else:
                found[(source.path, name)].append(prefix)
    return found


def _resolve(importer: str, specifier: str, known: set[str]) -> str | None:
    base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), specifier))
    stem = re.sub(r"\.(?:m|c)?js$", "", base)
    candidates = [base, *(stem + suffix for suffix in _JS_SUFFIXES)]
    candidates += [f"{base}/index{suffix}" for suffix in _JS_SUFFIXES]
    return next((path for path in candidates if path in known), None)


_NEST_CONTROLLER = re.compile(
    r"@Controller\(\s*(?:\{[^}]*?path\s*:\s*)?(?:(?P<q>['\"`])(?P<path>[^'\"`]*)(?P=q))?"
)
_NEST_ROUTE = re.compile(
    r"@(?P<verb>Get|Post|Put|Delete|Patch|All)\(\s*(?:(?P<q>['\"`])(?P<path>[^'\"`]*)(?P=q))?\s*\)"
)
_NEST_GLOBAL = re.compile(r"\.setGlobalPrefix\(\s*(?P<q>['\"`])(?P<path>[^'\"`]*)(?P=q)")


def nest(sources: list[Source]) -> Iterator[Endpoint]:
    """NestJS controllers: the global prefix, the controller's path and the route's path."""
    nest_sources = [source for source in sources if "@nestjs/" in source.code]
    found_global = next(
        (
            match.group("path")
            for source in nest_sources
            for match in code_matches(source, _NEST_GLOBAL)
        ),
        "",
    )
    for source in nest_sources:
        controllers = [
            (match.start(), match.group("path") or "")
            for match in code_matches(source, _NEST_CONTROLLER)
        ]
        for route in code_matches(source, _NEST_ROUTE):
            prefix = next(
                (path for start, path in reversed(controllers) if start < route.start()), None
            )
            if prefix is None:
                continue
            method = None if route.group("verb") == "All" else route.group("verb").upper()
            where = (source.path, line_at(source.code, route.start()))
            found = endpoint(
                method, joined(found_global, prefix, route.group("path") or ""), where, "nest"
            )
            if found is not None:
                yield found


# -- ASP.NET Core (C#) -------------------------------------------------------------------------

_CS_CLASS = re.compile(r"\bclass\s+(\w+)")
_CS_ROUTE_ATTRIBUTE = re.compile(r"\[\s*Route\(\s*\"([^\"]*)\"\s*\)\s*\]")
_CS_VERB = re.compile(
    r"\[\s*Http(?P<verb>Get|Post|Put|Delete|Patch)(?:\(\s*\"(?P<path>[^\"]*)\"[^)]*\))?\s*\]"
)
_CS_MINIMAL = re.compile(r"\.Map(?P<verb>Get|Post|Put|Delete|Patch)\(\s*\"(?P<path>[^\"]*)\"")


def aspnet(source: Source) -> Iterator[Endpoint]:
    code = source.code
    classes = [
        (found.start(), _controller_prefix(code, found))
        for found in code_matches(source, _CS_CLASS)
    ]
    for found in code_matches(source, _CS_VERB):
        prefix = next((path for start, path in reversed(classes) if start < found.start()), "")
        path = found.group("path") or ""
        full = path.lstrip("~") if path.startswith(("/", "~/")) else joined(prefix, path)
        route = endpoint(
            found.group("verb").upper(), full, (source.path, line_at(code, found.start())), "aspnet"
        )
        if route is not None:
            yield route
    for found in code_matches(source, _CS_MINIMAL):
        route = endpoint(
            found.group("verb").upper(),
            found.group("path"),
            (source.path, line_at(code, found.start())),
            "aspnet",
        )
        if route is not None:
            yield route


def _controller_prefix(code: str, declared: re.Match[str]) -> str:
    """The `[Route]` template among the attributes right before a class, with `[controller]`
    replaced by the class name without its `Controller` suffix."""
    start = declared.start()
    head = code[max(code.rfind(mark, 0, start) for mark in ";{}") + 1 : start]
    found = _CS_ROUTE_ATTRIBUTE.search(head)
    if found is None:
        return ""
    name = declared.group(1).removesuffix("Controller")
    return found.group(1).replace("[controller]", name)


# -- Go ----------------------------------------------------------------------------------------

_GO_HANDLE = re.compile(r"\.(?:HandleFunc|Handle)\(\s*\"(?P<pattern>[^\"]+)\"")
_GO_ROUTE = re.compile(
    r"\b(?P<obj>\w+)\.(?P<verb>GET|POST|PUT|DELETE|PATCH|Any)\(\s*\"(?P<path>/[^\"]*)\""
)
_GO_GROUP = re.compile(r"\b(?P<var>\w+)\s*:?=\s*(?P<parent>\w+)\.Group\(\s*\"(?P<path>[^\"]*)\"")


def go(source: Source) -> Iterator[Endpoint]:
    code = source.code
    for found in code_matches(source, _GO_HANDLE):
        method, _, path = found.group("pattern").rpartition(" ")
        if path.startswith("/") and (not method or method in METHODS):
            route = endpoint(
                method or None, path, (source.path, line_at(code, found.start())), "go"
            )
            if route is not None:
                yield route
    groups = {
        found.group("var"): (found.group("parent"), found.group("path"))
        for found in code_matches(source, _GO_GROUP)
    }
    for found in code_matches(source, _GO_ROUTE):
        method = None if found.group("verb") == "Any" else found.group("verb")
        path = joined(_group_prefix(groups, found.group("obj")), found.group("path"))
        route = endpoint(method, path, (source.path, line_at(code, found.start())), "go")
        if route is not None:
            yield route


def _group_prefix(groups: dict[str, tuple[str, str]], name: str) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    while name in groups and name not in seen:
        seen.add(name)
        name, path = groups[name]
        parts.insert(0, path)
    return joined(*parts)


# -- all servers -------------------------------------------------------------------------------


def endpoints(sources: list[Source]) -> list[Endpoint]:
    """Every route the repository's servers declare."""
    by_language: dict[str, list[Source]] = defaultdict(list)
    for source in sources:
        by_language[source.language].append(source)
    found = [
        *(
            route
            for source in by_language["java"] + by_language["kotlin"]
            for route in spring(source)
        ),
        *(route for source in by_language["python"] for route in python(source)),
        *(route for source in by_language["csharp"] for route in aspnet(source)),
        *(route for source in by_language["go"] for route in go(source)),
    ]
    scripts = by_language["javascript"] + by_language["typescript"]
    found += [*express(scripts), *nest(scripts)]
    return sorted(
        found, key=lambda route: (route.module, route.line, route.segments, route.method or "")
    )
