"""HTTP routes that servers in the repository declare, per framework (SPEC §9.2.1).

Spring (mappings under their own class's `@RequestMapping`), Flask and FastAPI (route decorators
on an app, blueprint or router created in the same file), Express (routes on an `express()` app,
and on routers or sub-apps that a top-level app mounts with a literal prefix), NestJS
(`@Controller` and `@Get`, under the `setGlobalPrefix` of the application whose bootstrap file
is above the controller), ASP.NET Core (`[Route]` on the controller and `[HttpGet]` on the
action; minimal `MapGet` on the app or its `MapGroup`s) and Go (`HandleFunc`, gorilla, gin and
echo, under their groups and subrouters). A route whose full path cannot be known (a prefix
added where a router is mounted, a path in a constant) is left out: the graph under-reports and
never over-reports. Declarations are read from code, never from comments or strings.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from spokeshave.datastores.source import Source, closing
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


def arguments(source: Source, opening: int) -> str | None:
    """The text between a parenthesis at `opening` and its match, or `None` without one."""
    if opening >= len(source.bare) or source.bare[opening] != "(":
        return None
    return source.code[opening + 1 : closing(source.bare, opening)]


def literals(text: str) -> list[str] | None:
    """The string literals of an argument that is a literal or a list of literals; `None` when
    it holds anything else (a constant, a concatenation), whose value is unknown."""
    found = re.findall(r"\"([^\"]*)\"|'([^']*)'|`([^`$]*)`", text)
    rest = re.sub(r"\"[^\"]*\"|'[^']*'|`[^`$]*`", "", text)
    if re.sub(r"[\s,{}\[\]()]|\barrayOf\b|\blistOf\b", "", rest):
        return None
    return ["".join(groups) for groups in found]


def skip_space(text: str, index: int) -> int:
    while index < len(text) and text[index] in " \t\r\n":
        index += 1
    return index


def first_argument(text: str) -> str:
    depth = 0
    for index, char in enumerate(text):
        depth += {"{": 1, "[": 1, "(": 1, "}": -1, "]": -1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            return text[:index]
    return text


@dataclass(frozen=True)
class Scope:
    """A class: where its body starts and ends, and the annotations or attributes above it."""

    name: str
    body: tuple[int, int]
    head: str  # the annotations, decorators or attributes before the declaration (code)


_CLASS = re.compile(r"\b(?:class|interface|object)\s+(\w+)[^{;]*\{")


def scopes(source: Source) -> list[Scope]:
    found = []
    for declared in _CLASS.finditer(source.bare):
        opening = declared.end() - 1
        start = max(source.bare.rfind(mark, 0, declared.start()) for mark in ";{}") + 1
        head = source.code[start : declared.start()]
        found.append(Scope(declared.group(1), (opening, closing(source.bare, opening)), head))
    return found


def enclosing(classes: list[Scope], index: int) -> Scope | None:
    """The innermost class whose body holds a position."""
    inside = [scope for scope in classes if scope.body[0] < index < scope.body[1]]
    return max(inside, key=lambda scope: scope.body[0]) if inside else None


# -- Spring (Java, Kotlin) ---------------------------------------------------------------------

_SPRING = re.compile(r"@(?P<kind>Get|Post|Put|Delete|Patch|Request)Mapping\b")
_REQUEST_MAPPING = re.compile(r"@RequestMapping\b\s*")


@dataclass(frozen=True)
class Mapping:
    """One Spring request mapping on a method: its method, full path and line."""

    method: str | None
    path: str
    line: int


def spring_mappings(source: Source) -> Iterator[Mapping]:
    """The method mappings of a file under their own class's `@RequestMapping` paths; mappings
    whose path or class path is not a literal are left out."""
    classes = scopes(source)
    for found in code_matches(source, _SPRING):
        scope = enclosing(classes, found.start())
        if scope is None:
            continue  # on a class itself, or outside any class
        args = arguments(source, skip_space(source.bare, found.end()))
        paths, prefixes = spring_paths(args), _class_paths(scope)
        if paths is None or prefixes is None:
            continue
        method = _spring_method(found.group("kind"), args or "")
        for prefix in prefixes:
            for path in paths:
                yield Mapping(method, joined(prefix, path), line_at(source.code, found.start()))


def _class_paths(scope: Scope) -> list[str] | None:
    found = _REQUEST_MAPPING.search(scope.head)
    if found is None:
        return [""]
    rest = scope.head[found.end() :]
    if not rest.startswith("("):
        return [""]
    depth, end = 0, len(rest)
    for index, char in enumerate(rest):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth == 0:
            end = index
            break
    return spring_paths(rest[1:end])


def spring_paths(args: str | None) -> list[str] | None:
    """The paths of a mapping: `[""]` without any, `None` when one is not a literal."""
    if args is None or not args.strip():
        return [""]
    keyed = re.search(r"\b(?:value|path)\s*=\s*", args)
    if keyed is not None:
        return literals(first_argument(args[keyed.end() :]))
    if re.match(r"\s*\w+\s*=", args):
        return [""]  # only other attributes, such as produces = ...
    return literals(first_argument(args))


def _spring_method(kind: str, args: str) -> str | None:
    if kind != "Request":
        return kind.upper()
    found = re.search(
        r"\bmethod\s*=\s*[\[{]?\s*(?:RequestMethod\.)?(GET|POST|PUT|DELETE|PATCH)", args
    )
    return found.group(1) if found else None


def spring(source: Source) -> Iterator[Endpoint]:
    if "@FeignClient" in source.bare:
        return  # a Feign client declares the calls it makes, not routes (see clients)
    for mapping in spring_mappings(source):
        found = endpoint(mapping.method, mapping.path, (source.path, mapping.line), "spring")
        if found is not None:
            yield found


# -- Flask and FastAPI (Python) ----------------------------------------------------------------

_PY_OWNER = re.compile(
    r"^(?P<var>\w+)\s*(?::[^=\n]*)?=\s*(?:\w+\.)*(?P<kind>FastAPI|Flask|APIRouter|Blueprint)\(",
    re.M,
)
_PY_ROUTE = re.compile(r"@(?P<obj>\w+)\.(?P<verb>route|get|post|put|delete|patch|api_route)\(")
_PY_MOUNT = re.compile(r"\.(?:include_router|register_blueprint)\(")
_ROUTERS = ("APIRouter", "Blueprint")


def python(sources: list[Source]) -> Iterator[Endpoint]:
    """Routes on apps, routers and blueprints created in the same file. When any router or
    blueprint is mounted with a prefix somewhere, no router or blueprint route is kept: which
    one gets the prefix is not known."""
    prefixed = any(
        re.search(r"\b(?:url_)?prefix\s*=", arguments(source, found.end() - 1) or "")
        for source in sources
        for found in code_matches(source, _PY_MOUNT)
    )
    for source in sources:
        yield from _python_routes(source, prefixed)


def _python_routes(source: Source, prefixed: bool) -> Iterator[Endpoint]:
    owners = {
        found.group("var"): (found.group("kind"), arguments(source, found.end() - 1) or "")
        for found in code_matches(source, _PY_OWNER)
    }
    for found in code_matches(source, _PY_ROUTE):
        kind, args = owners.get(found.group("obj"), ("", ""))
        if not kind or (kind in _ROUTERS and prefixed):
            continue
        call = arguments(source, found.end() - 1) or ""
        path = re.match(r"""\s*[rRuUbB]?(["'])(/[^"']*)\1""", call)
        if path is None:
            continue
        prefix = _keyword(r"(?:url_prefix|prefix)", args) or ""
        where = (source.path, line_at(source.code, found.start()))
        for method in _python_methods(found.group("verb"), call):
            route = endpoint(method, joined(prefix, path.group(2)), where, "python")
            if route is not None:
                yield route


def _keyword(name: str, args: str) -> str | None:
    found = re.search(rf"\b{name}\s*=\s*[\"']([^\"']*)[\"']", args)
    return found.group(1) if found else None


def _python_methods(verb: str, call: str) -> list[str | None]:
    if verb not in ("route", "api_route"):
        return [verb.upper()]
    listed = re.search(r"\bmethods\s*=\s*([\[(][^\])]*[\])])", call)
    if listed is None:
        return ["GET"] if verb == "route" else [None]
    return [method.upper() for method in re.findall(r"[\"'](\w+)[\"']", listed.group(1))]


# -- Express and NestJS (JavaScript, TypeScript) -----------------------------------------------

_JS_APP = re.compile(
    r"(?:const|let|var)\s+(\w+)\s*(?::[^=]*)?=\s*"
    r"(?P<kind>express\s*\(\s*\)|(?:express\.)?Router\s*\()"
)
_JS_ROUTE = re.compile(
    r"\b(?P<obj>\w+)\.(?P<verb>get|post|put|delete|patch|all)\(\s*"
    r"(?P<q>['\"`])(?P<path>/[^'\"`$]*)(?P=q)"
)
_JS_MOUNT = re.compile(
    r"\b(?P<owner>\w+)\.use\(\s*(?P<q>['\"`])(?P<path>/[^'\"`$]*)(?P=q)\s*,\s*(?P<name>\w+)\s*[,)]"
)
_JS_IMPORT = re.compile(
    r"import\s+(?P<a>\w+)\s+from\s+['\"](?P<f>\.[^'\"]+)['\"]"
    r"|(?:const|let|var)\s+(?P<b>\w+)\s*=\s*require\(\s*['\"](?P<g>\.[^'\"]+)['\"]\s*\)"
)
_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
Owner = tuple[str, str]  # a module and a variable in it ("" for what the module exports)


@dataclass(frozen=True)
class _Mount:
    owner: Owner  # what mounts
    target: Owner  # what is mounted
    prefix: str


def express(sources: list[Source]) -> Iterator[Endpoint]:
    """Routes on an `express()` app that nothing mounts, and on routers and sub-apps that only
    top-level apps mount, under those mounts' literal prefixes. Anything mounted by a router, or
    not mounted at all (a router), has an unknown full path and is left out."""
    apps = {
        (source.path, found.group(1)): "Router" not in found.group("kind")
        for source in sources
        for found in code_matches(source, _JS_APP)
    }
    mounts = _mounts(sources)
    for source in sources:
        for found in code_matches(source, _JS_ROUTE):
            prefixes = _express_prefixes((source.path, found.group("obj")), apps, mounts)
            method = None if found.group("verb") == "all" else found.group("verb").upper()
            where = (source.path, line_at(source.code, found.start()))
            for prefix in prefixes:
                route = endpoint(method, joined(prefix, found.group("path")), where, "express")
                if route is not None:
                    yield route


def _express_prefixes(key: Owner, apps: dict[Owner, bool], mounts: list[_Mount]) -> list[str]:
    if key not in apps:
        return []
    targeted = {mount.target[0] for mount in mounts}
    mine = [mount for mount in mounts if mount.target in (key, (key[0], ""))]
    if not mine:
        return [""] if apps[key] and key[0] not in targeted else []
    trusted = [m for m in mine if apps.get(m.owner) and m.owner[0] not in targeted]
    return [mount.prefix for mount in trusted] if len(trusted) == len(mine) else []


def _mounts(sources: list[Source]) -> list[_Mount]:
    known = {source.path for source in sources}
    found: list[_Mount] = []
    for source in sources:
        imports = {
            match.group("a") or match.group("b"): match.group("f") or match.group("g")
            for match in code_matches(source, _JS_IMPORT)
        }
        for mount in code_matches(source, _JS_MOUNT):
            name, owner = mount.group("name"), (source.path, mount.group("owner"))
            target = (source.path, name)
            if name in imports:
                resolved = _resolve(source.path, imports[name], known)
                target = (resolved, "") if resolved else ("", name)
            found.append(_Mount(owner, target, mount.group("path")))
    return found


def _resolve(importer: str, specifier: str, known: set[str]) -> str | None:
    base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), specifier))
    stem = re.sub(r"\.(?:m|c)?js$", "", base)
    candidates = [base, *(stem + suffix for suffix in _JS_SUFFIXES)]
    candidates += [f"{base}/index{suffix}" for suffix in _JS_SUFFIXES]
    return next((path for path in candidates if path in known), None)


_NEST_CONTROLLER = re.compile(r"@Controller\s*\(")
_NEST_ROUTE = re.compile(r"@(?P<verb>Get|Post|Put|Delete|Patch|All)\s*\(")
_NEST_BOOTSTRAP = re.compile(r"\bNestFactory\.create\b")
_NEST_GLOBAL = re.compile(r"\.setGlobalPrefix\(\s*(?P<q>['\"`])(?P<path>[^'\"`]*)(?P=q)")


def nest(sources: list[Source]) -> Iterator[Endpoint]:
    """NestJS controllers: the global prefix of the application whose bootstrap file sits in
    the deepest directory above the controller, the controller's path and the route's path."""
    nest_sources = [source for source in sources if "@nestjs/" in source.code]
    bootstraps = {
        posixpath.dirname(source.path): next(
            (match.group("path") for match in code_matches(source, _NEST_GLOBAL)), ""
        )
        for source in nest_sources
        if any(code_matches(source, _NEST_BOOTSTRAP))
    }
    for source in nest_sources:
        root = _bootstrap_of(source.path, bootstraps)
        if root is not None:
            yield from _nest_routes(source, bootstraps[root])


def _bootstrap_of(path: str, bootstraps: dict[str, str]) -> str | None:
    above = [root for root in bootstraps if not root or path.startswith(f"{root}/")]
    return max(above, key=len) if above else None


def _nest_routes(source: Source, global_prefix: str) -> Iterator[Endpoint]:
    classes = scopes(source)
    for found in code_matches(source, _NEST_ROUTE):
        scope = enclosing(classes, found.start())
        controller = _NEST_CONTROLLER.search(scope.head) if scope else None
        if scope is None or controller is None:
            continue
        prefix = _nest_path(scope.head[controller.end() - 1 :])
        path = _nest_path(source.code[found.end() - 1 :])
        if prefix is None or path is None:
            continue
        method = None if found.group("verb") == "All" else found.group("verb").upper()
        where = (source.path, line_at(source.code, found.start()))
        route = endpoint(method, joined(global_prefix, prefix, path), where, "nest")
        if route is not None:
            yield route


def _nest_path(call: str) -> str | None:
    """The path of `(...)`: empty without one, `None` when it is not a literal."""
    inner = call[1 : call.find(")")] if ")" in call else ""
    keyed = re.search(r"\bpath\s*:\s*", inner)
    paths = literals(first_argument(inner[keyed.end() :] if keyed else inner))
    if paths is None:
        return None
    return paths[0] if paths else ""


# -- ASP.NET Core (C#) -------------------------------------------------------------------------

_CS_VERB = re.compile(r"\[\s*Http(?P<verb>Get|Post|Put|Delete|Patch)\b")
_CS_ROUTE = re.compile(r"\[\s*Route\s*\(\s*\"([^\"]*)\"\s*\)\s*\]")
_CS_MINIMAL = re.compile(
    r"\b(?P<obj>\w+)\s*\.Map(?P<verb>Get|Post|Put|Delete|Patch)\(\s*\"(?P<path>[^\"]*)\""
)
_CS_GROUP = re.compile(
    r"\b(?P<var>\w+)\s*=\s*(?P<parent>\w+)\s*\.MapGroup\(\s*\"(?P<path>[^\"]*)\"\s*\)"
)
_CS_APP = re.compile(r"\b(\w+)\s*=\s*(?:[^;=]*\.Build\(\)\s*;|WebApplication\.Create\()")


def aspnet(source: Source) -> Iterator[Endpoint]:
    yield from _controllers(source)
    groups = _groups(source, _CS_GROUP)
    engines = {found.group(1) for found in code_matches(source, _CS_APP)}
    for found in code_matches(source, _CS_MINIMAL):
        prefix = group_prefix(groups, engines, (found.group("obj"), found.start()))
        if prefix is None:
            continue
        where = (source.path, line_at(source.code, found.start()))
        path = joined(prefix, found.group("path"))
        route = endpoint(found.group("verb").upper(), path, where, "aspnet")
        if route is not None:
            yield route


def _controllers(source: Source) -> Iterator[Endpoint]:
    classes = scopes(source)
    for found in code_matches(source, _CS_VERB):
        scope = enclosing(classes, found.start())
        path = _action_path(source, found.end())
        prefix = _controller_prefix(scope) if scope else None
        if prefix is None or path is None or _CS_ROUTE.search(_attributes(source, found.start())):
            continue  # a method-level [Route], or a template that is not a literal
        full = path.lstrip("~") if path.startswith(("/", "~/")) else joined(prefix, path)
        where = (source.path, line_at(source.code, found.start()))
        route = endpoint(found.group("verb").upper(), full, where, "aspnet")
        if route is not None:
            yield route


def _action_path(source: Source, after: int) -> str | None:
    args = arguments(source, skip_space(source.bare, after))
    if not args or re.match(r"\s*\w+\s*=", args):
        return ""
    paths = literals(first_argument(args))
    return None if paths is None else (paths[0] if paths else "")


def _attributes(source: Source, index: int) -> str:
    """The run of `[...]` attributes around a position, in code."""
    start = index
    while (before := source.bare[:start].rstrip()).endswith("]") and "[" in before:
        start = before.rfind("[")
    end = closing(source.bare, index)
    while (after := skip_space(source.bare, end + 1)) < len(source.bare) and source.bare[
        after
    ] == "[":
        end = closing(source.bare, after)
    return source.code[start : end + 1]


def _controller_prefix(scope: Scope) -> str | None:
    """The class's `[Route]` template, `[controller]` replaced by the class name without its
    `Controller` suffix; `None` for a template with `[action]` or `[area]`, whose value varies."""
    found = _CS_ROUTE.search(scope.head)
    if found is None:
        return ""
    template = found.group(1).replace("[controller]", scope.name.removesuffix("Controller"))
    return None if "[" in template else template


# -- Go ----------------------------------------------------------------------------------------

_GO_HANDLE = re.compile(r"\b(?P<obj>\w+)\.(?:HandleFunc|Handle)\(\s*\"(?P<pattern>[^\"]+)\"")
_GO_ROUTE = re.compile(
    r"\b(?P<obj>\w+)\.(?P<verb>GET|POST|PUT|DELETE|PATCH|Any)\(\s*\"(?P<path>/[^\"]*)\""
)
_GO_GROUP = re.compile(
    r"\b(?P<var>\w+)\s*:?=\s*(?P<parent>\w+)\.(?:Group|PathPrefix)\(\s*\"(?P<path>[^\"]*)\"\s*\)"
)
_GO_ENGINE = re.compile(
    r"\b(\w+)\s*:?=\s*(?:gin\.(?:Default|New)|echo\.New|http\.NewServeMux|mux\.NewRouter)\(\)"
    r"|\b(\w+)\s+\*(?:gin\.Engine|echo\.Echo|http\.ServeMux|mux\.Router)\b"
)


def go(source: Source) -> Iterator[Endpoint]:
    routes = _GoRoutes(source, _groups(source, _GO_GROUP), _go_engines(source))
    for found in code_matches(source, _GO_HANDLE):
        yield from routes.handled(found)
    for found in code_matches(source, _GO_ROUTE):
        yield from routes.routed(found)


def _go_engines(source: Source) -> set[str]:
    """The variables that hold a router without a prefix: `http` and the engines created."""
    found = code_matches(source, _GO_ENGINE)
    return {"http"} | {name for each in found for name in each.groups() if name}


@dataclass(frozen=True)
class _GoRoutes:
    """The routes of one Go file, read against its groups and engines."""

    source: Source
    groups: list[Group]
    engines: set[str]

    def handled(self, found: re.Match[str]) -> Iterator[Endpoint]:
        """The routes of a `HandleFunc`/`Handle` call: its pattern's method, or gorilla's."""
        method, _, path = found.group("pattern").rpartition(" ")
        prefix = self._prefix(found)
        if prefix is None or not _go_pattern(method, path):
            return
        methods = [method] if method else _gorilla_methods(self.source, found.end())
        yield from self._endpoints(methods, joined(prefix, path), found)

    def routed(self, found: re.Match[str]) -> Iterator[Endpoint]:
        """The route of a gin/echo verb call; `Any` matches every method."""
        prefix = self._prefix(found)
        if prefix is None:
            return
        method = None if found.group("verb") == "Any" else found.group("verb")
        yield from self._endpoints([method], joined(prefix, found.group("path")), found)

    def _prefix(self, found: re.Match[str]) -> str | None:
        return group_prefix(self.groups, self.engines, (found.group("obj"), found.start()))

    def _endpoints(
        self, methods: list[str | None], path: str, found: re.Match[str]
    ) -> Iterator[Endpoint]:
        where = (self.source.path, line_at(self.source.code, found.start()))
        for method in methods:
            route = endpoint(method, path, where, "go")
            if route is not None:
                yield route


def _go_pattern(method: str, path: str) -> bool:
    """Whether a `HandleFunc` pattern is a path, with no method or a known one."""
    return path.startswith("/") and (not method or method in METHODS)


def _gorilla_methods(source: Source, after: int) -> list[str | None]:
    """The methods of a gorilla route, `.Methods("GET", ...)` after its `HandleFunc(...)`."""
    opening = source.bare.rfind("(", 0, after)
    end = closing(source.bare, opening) + 1
    chained = re.match(r"\s*\.Methods\(([^)]*)\)", source.code[end:])
    if chained is None:
        return [None]
    return [method.upper() for method in re.findall(r"\"(\w+)\"", chained.group(1))] or [None]


Group = tuple[int, str, str, str]  # position, variable, parent variable, path


def _groups(source: Source, pattern: re.Pattern[str]) -> list[Group]:
    return [
        (found.start(), found.group("var"), found.group("parent"), found.group("path"))
        for found in code_matches(source, pattern)
    ]


def group_prefix(groups: list[Group], engines: set[str], use: tuple[str, int]) -> str | None:
    """The prefix of the router variable at a position: the path of the group it was last
    assigned before that position, under its parent's prefix; empty for an engine; `None`
    when the variable is neither (a parameter whose prefix is unknown)."""
    name, position = use
    assigned = [group for group in groups if group[1] == name and group[0] < position]
    if not assigned:
        return "" if name in engines else None
    position, _, parent, path = max(assigned)
    prefix = group_prefix(groups, engines, (parent, position))
    return None if prefix is None else joined(prefix, path)


# -- all servers -------------------------------------------------------------------------------


def endpoints(sources: list[Source]) -> list[Endpoint]:
    """Every route the repository's servers declare."""
    by_language: dict[str, list[Source]] = defaultdict(list)
    for source in sources:
        by_language[source.language].append(source)
    jvm = by_language["java"] + by_language["kotlin"]
    found = [
        *(route for source in jvm for route in spring(source)),
        *python(by_language["python"]),
        *(route for source in by_language["csharp"] for route in aspnet(source)),
        *(route for source in by_language["go"] for route in go(source)),
    ]
    scripts = by_language["javascript"] + by_language["typescript"]
    found += [*express(scripts), *nest(scripts)]
    return sorted(found, key=lambda r: (r.module, r.line, r.segments, r.method or ""))
