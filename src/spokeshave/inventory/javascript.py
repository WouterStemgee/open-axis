"""npm, pnpm, Yarn, Bower and LibMan manifests and lockfiles."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

from spokeshave.inventory.core import Dependency, indented, license_of, unquoted

_INTERNAL = ("workspace:", "file:", "link:", "portal:")
_PRODUCTION = ("dependencies", "optionalDependencies")


def package_lock(path: str, text: str) -> Iterator[Dependency]:
    """`package-lock.json` and `npm-shrinkwrap.json`, lockfile versions 1 to 3."""
    data = json.loads(text)
    packages = data.get("packages")
    if isinstance(packages, dict):
        yield from _packages(path, packages)
    elif isinstance(data.get("dependencies"), dict):
        yield from _tree(path, data["dependencies"])


def _packages(path: str, packages: Mapping[str, Any]) -> Iterator[Dependency]:
    lockfile = _Lockfile.of(path, packages)
    for key, entry in packages.items():
        if _kept(key, entry):
            yield lockfile.dependency(key, entry)


def _kept(key: str, entry: object) -> bool:
    """An installed package that production needs. `devOptional` marks an optional dependency of
    a production package, so it is kept."""
    return (
        "node_modules/" in key
        and isinstance(entry, dict)
        and not (entry.get("dev") or entry.get("extraneous"))
    )


@dataclass(frozen=True)
class _Lockfile:
    """A lockfile's path and the production dependencies its root and workspaces declare."""

    path: str
    direct: frozenset[str]  # the root's and every workspace's
    own: frozenset[str]  # the root package's alone

    @classmethod
    def of(cls, path: str, packages: Mapping[str, Any]) -> _Lockfile:
        """Every entry outside `node_modules/` is the root or a workspace. Only the root
        package's own are roots: a workspace's count through its manifest, when it is in scope."""
        tops = [entry for key, entry in packages.items() if "node_modules/" not in key]
        return cls(path, _production(tops), _production([packages.get("")]))

    def dependency(self, key: str, entry: Mapping[str, Any]) -> Dependency:
        """The package installed at `key`. A link is a workspace package of this repository:
        not missing, and not sent."""
        installed = key.rsplit("node_modules/", 1)[1]
        if entry.get("link"):
            return Dependency("npm", installed, None, self.path, provided=True)
        name = str(entry.get("name") or installed)  # an alias records the real package name
        return Dependency(
            "npm",
            name,
            _version(entry),
            self.path,
            direct=key.count("node_modules/") == 1 and installed in self.direct,
            root=key == f"node_modules/{installed}" and installed in self.own,
            locked=True,
            license=license_of(entry.get("license")),
            requires=_names(entry, *_PRODUCTION),
            installed_as=_alias(name, installed),
        )


def _version(entry: Mapping[str, Any]) -> str | None:
    return str(entry.get("version") or "") or None


def _alias(name: str, installed: str) -> str | None:
    """The name a package is installed under, when an alias differs from its own."""
    return installed if name != installed else None


def _production(entries: Iterable[object]) -> frozenset[str]:
    """The names in the production sections of the entries that are packages."""
    return frozenset(
        name for entry in entries if isinstance(entry, dict) for name in _names(entry, *_PRODUCTION)
    )


def _tree(path: str, dependencies: Mapping[str, Any]) -> Iterator[Dependency]:
    """Lockfile version 1: a nested tree; `requires` lists what each package needs."""
    for name, entry in dependencies.items():
        if not isinstance(entry, dict) or entry.get("dev"):
            continue
        version = str(entry.get("version") or "")
        if not version.startswith(_INTERNAL):
            yield Dependency(
                "npm",
                name,
                version or None,
                path,
                direct=False,
                locked=True,
                requires=tuple(entry.get("requires") or {}),
            )
        if isinstance(entry.get("dependencies"), dict):
            yield from _tree(path, entry["dependencies"])


def _names(entry: Mapping[str, Any], *sections: str) -> tuple[str, ...]:
    return tuple(name for section in sections for name in (entry.get(section) or {}))


def package_json(path: str, text: str) -> Iterator[Dependency]:
    """Production dependencies (`dependencies`, `optionalDependencies`) of a `package.json`."""
    data = json.loads(text)
    for section in _PRODUCTION:
        for name, spec in (data.get(section) or {}).items():
            if isinstance(spec, str) and not spec.startswith(_INTERNAL):
                alias = re.fullmatch(r"npm:(@?[^@]+)(?:@(.+))?", spec)
                if alias:  # `"my-lodash": "npm:lodash@^4"` installs lodash as my-lodash
                    yield Dependency("npm", alias.group(1), alias.group(2), path, installed_as=name)
                else:
                    yield Dependency("npm", name, _range(spec), path)


def _range(spec: str) -> str | None:
    """A declared range; catalog references (`catalog:`) resolve only through the lockfile."""
    return None if spec.startswith("catalog:") else spec


def yarn_lock(path: str, text: str) -> Iterator[Dependency]:
    """`yarn.lock`, classic and Berry: every resolved package with what it depends on."""
    entry: dict[str, Any] | None = None
    in_dependencies = False
    for indent, stripped in indented(text):
        if indent == 0:
            yield from _yarn_entry(path, entry)
            entry = _yarn_header(stripped)
            in_dependencies = False
        elif entry is not None and indent == 2:  # noqa: PLR2004 - a field of the entry
            in_dependencies = stripped in ("dependencies:", "optionalDependencies:")
            version = re.match(r'^version:?\s+"?([^"\s]+)"?$', stripped)
            if version:
                entry["version"] = version.group(1)
            if re.match(r"^linkType:\s*soft", stripped):
                entry["internal"] = True  # a workspace package of this repository
        elif entry is not None and in_dependencies and indent == 4:  # noqa: PLR2004
            entry["requires"].append(_yarn_dependency_name(stripped))
    yield from _yarn_entry(path, entry)


def _yarn_header(line: str) -> dict[str, Any] | None:
    if not line.endswith(":") or line.startswith("__metadata"):
        return None
    first = line.rstrip(":").split(",")[0].strip().strip('"')
    at = first.find("@", 1)
    if at < 0 or first[at + 1 :].startswith(_INTERNAL):
        return None
    name, specifier = first[:at], first[at + 1 :]
    target = specifier.removeprefix("npm:")
    # `my-lodash@npm:lodash@^4` is an alias; Berry's `express@npm:^4.18.0` is a plain range.
    real = _aliased(target) if specifier.startswith("npm:") and "@" in target[1:] else name
    return {
        "name": real,
        "installed_as": name if real != name else None,
        "version": None,
        "requires": [],
    }


def _aliased(target: str) -> str:
    """The package name of an alias target such as `lodash@^4` or `@scope/pkg@1.0.0`."""
    at = target.find("@", 1)
    return target[:at] if at > 0 else target


# A pnpm version that names another package: `lodash@4.17.21`, `@scope/pkg@1.0.0`; not a git,
# tarball or path specifier.
_PNPM_ALIAS = re.compile(r"^/?((?:@[^/@\s]+/)?[^/@:\s]+)@(\d[^\s]*)$")


def _yarn_dependency_name(line: str) -> str:
    if line.startswith('"'):
        return line[1:].split('"', 1)[0]
    return re.split(r"[\s:]", line, maxsplit=1)[0]


def _yarn_entry(path: str, entry: dict[str, Any] | None) -> Iterator[Dependency]:
    if entry is not None and entry.get("internal"):  # a workspace package of this repository
        yield Dependency("npm", entry["name"], None, path, provided=True)
    elif entry is not None and entry["version"]:
        yield Dependency(
            "npm",
            entry["name"],
            entry["version"],
            path,
            direct=False,
            locked=True,
            requires=tuple(entry["requires"]),
            installed_as=entry.get("installed_as"),
        )


_GROUP, _PACKAGE, _FIELD = 4, 6, 8  # indentation of importers in pnpm-lock.yaml
_Lines = list[tuple[int, str]]  # indentation and text of each line


def pnpm_lock(path: str, text: str) -> Iterator[Dependency]:
    """`pnpm-lock.yaml`, lockfile versions 5 to 9: each importer's production dependencies as
    direct ones, and the packages and snapshots with what they depend on."""
    section = ""
    lines: dict[str, _Lines] = {"importers": [], "packages": [], "snapshots": []}
    for indent, stripped in indented(text):
        if indent == 0:
            section = stripped.rstrip(":")
        elif section in lines:
            lines[section].append((indent, stripped))
    yield from _pnpm_importers(path, lines["importers"])
    requires: dict[tuple[str, str], list[str]] = {}
    peers: dict[tuple[str, str], set[str]] = {}
    for section_lines in (lines["packages"], lines["snapshots"]):
        for key, needed, peer_names in _pnpm_packages(section_lines):
            requires.setdefault(key, []).extend(needed)
            peers.setdefault(key, set()).update(peer_names)
    for key, needed in sorted(requires.items()):
        # Peers are provided by whoever depends on the package, so they are not followed: a
        # snapshot lists resolved peers among its dependencies, even development-only ones.
        own = [name for name in dict.fromkeys(needed) if name not in peers[key]]
        yield Dependency(
            "npm", key[0], key[1], path, direct=False, locked=True, requires=tuple(own)
        )


def _pnpm_importers(path: str, lines: _Lines) -> Iterator[Dependency]:
    for package in _pnpm_versions(lines):
        yield _pnpm_importer(path, package)


def _pnpm_versions(lines: _Lines) -> Iterator[tuple[str, str]]:
    """Each production dependency of the importers, with the version its `version:` field
    records."""
    for group, group_lines in _blocks(lines, _at(_GROUP)):
        if group.rstrip(":") in _PRODUCTION:
            for package, fields in _blocks(group_lines, _at(_PACKAGE)):
                yield from _pnpm_version(package, fields)


def _pnpm_version(package: str, fields: _Lines) -> Iterator[tuple[str, str]]:
    if package.endswith(":"):
        for indent, line in fields:
            if indent == _FIELD and line.startswith("version:"):
                version = unquoted(line.split(":", 1)[1]).split("(", 1)[0]
                yield unquoted(package.rstrip(":")), version


def _pnpm_importer(path: str, package: tuple[str, str]) -> Dependency:
    """An importer's dependency, given its name and version."""
    name, version = package
    if version.startswith(_INTERNAL):  # a workspace package of this repository
        return Dependency("npm", name, None, path, provided=True)
    alias = _PNPM_ALIAS.match(version)  # `my-lodash: lodash@4.17.21`
    real, locked = (alias.group(1), alias.group(2)) if alias else package
    return Dependency("npm", real, locked, path, locked=True, installed_as=_alias(real, name))


def _blocks(lines: _Lines, is_header: Callable[[int, str], bool]) -> Iterator[tuple[str, _Lines]]:
    """The text of each header line, with the lines after it up to the next header. Lines before
    the first header belong to no block."""
    starts = [i for i, (indent, text) in enumerate(lines) if is_header(indent, text)]
    for start, end in pairwise([*starts, len(lines)]):
        yield lines[start][1], lines[start + 1 : end]


def _at(level: int) -> Callable[[int, str], bool]:
    """A test of whether a line is at indentation `level`."""
    return lambda indent, _text: indent == level


_PnpmPackage = tuple[tuple[str, str], list[str], list[str]]
_PNPM_PACKAGE = re.compile(r":(?:\s*\{\})?$")  # `name@1.0.0:`, or `name@1.0.0: {}` with no fields


def _pnpm_needed(line: str) -> str:
    """The package a dependency line needs: its name, or the target of an alias
    (`my-lodash: lodash@4.17.21`)."""
    name, _, value = line.partition(":")
    alias = _PNPM_ALIAS.match(unquoted(value.strip()))
    return alias.group(1) if alias else unquoted(name)


def _pnpm_packages(lines: _Lines) -> Iterator[_PnpmPackage]:
    """Each package's key, dependencies and peer dependencies."""
    for header, body in _blocks(lines, _is_pnpm_package):
        key = _pnpm_key(_PNPM_PACKAGE.sub("", header))
        if key is not None:
            needed, peers = _pnpm_dependencies(body)
            yield key, needed, peers


def _is_pnpm_package(indent: int, text: str) -> bool:
    return indent == 2 and _PNPM_PACKAGE.search(text) is not None  # noqa: PLR2004


def _pnpm_dependencies(fields: _Lines) -> tuple[list[str], list[str]]:
    """What a package's fields say it needs, and its peer dependencies."""
    entries = list(_pnpm_entries(fields))
    needed = [_pnpm_needed(text) for field, text in entries if field in _PRODUCTION]
    peers = [
        unquoted(text.split(":", 1)[0]) for field, text in entries if field == "peerDependencies"
    ]
    return needed, peers


def _pnpm_entries(fields: _Lines) -> Iterator[tuple[str, str]]:
    """Each entry of a package's fields (at indentation 6), with the field it is in."""
    for field, entries in _blocks(fields, _at(4)):
        for indent, text in entries:
            if indent == 6:  # noqa: PLR2004
                yield field.rstrip(":"), text


_PNPM_V5 = re.compile(r"^(@?[^@/]+(?:/[^@/]+)?)/(\d[^/_]*)(?:_.*)?$")


def _pnpm_key(raw: str) -> tuple[str, str] | None:
    """`/name@1.0.0`, `name@1.0.0(peer@2.0.0)`, or in version 5 `/name/1.0.0_peer@2.0.0`."""
    key = unquoted(raw).lstrip("/").split("(", 1)[0]
    old = _PNPM_V5.match(key)
    if old:
        return old.group(1), old.group(2)
    at = key.rfind("@")
    return (key[:at], key[at + 1 :]) if at > 0 else None


def bower_json(path: str, text: str) -> Iterator[Dependency]:
    """Bower packages, looked up as the npm packages of the same name; Bower has no lockfile."""
    for name, spec in (json.loads(text).get("dependencies") or {}).items():
        if isinstance(spec, str):
            yield Dependency("npm", name, spec, path, lockable=False)


def libman_json(path: str, text: str) -> Iterator[Dependency]:
    """Client-side libraries that LibMan copies from a CDN, at pinned versions."""
    data = json.loads(text)
    default = data.get("defaultProvider")
    for library in data.get("libraries") or []:
        if not isinstance(library, dict) or (library.get("provider") or default) == "filesystem":
            continue
        reference = str(library.get("library") or "")
        at = reference.rfind("@")
        if at > 0:
            yield Dependency(
                "npm", reference[:at], reference[at + 1 :], path, locked=True, lockable=False
            )
