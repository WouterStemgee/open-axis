"""The role of every file, from its path, its category and its source text (SPEC §9.2.9).

A file gets the first role that applies:

1. `test` for test code, `story` for a story (`*.stories.*`, `*.story.*`);
2. the first role of `roles.define` whose patterns match it;
3. `style` for a stylesheet, `i18n` for a message catalogue;
4. for JavaScript and TypeScript, the role most of its exports have ([javascript](javascript.py)),
   types left out unless it exports nothing else; a declaration file (`.d.ts`) is `types`.

Other files have no role.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from open_axis.core.config import Config
from open_axis.dependencies import SourceModule
from open_axis.roles import javascript
from open_axis.roles.javascript import ADAPTER, COMPONENT, HOOK, LOGIC, STYLE, TYPES, Export
from open_axis.sources.globs import matches_any
from open_axis.sources.scope import Category, ClassifiedFile

TEST, STORY, I18N = "test", "story", "i18n"
BUILTIN = (COMPONENT, HOOK, STYLE, LOGIC, TYPES, ADAPTER, TEST, STORY, I18N)
VIEW, MODEL = "view", "model"
SIDES = {COMPONENT: VIEW, STYLE: VIEW, HOOK: MODEL, LOGIC: MODEL, ADAPTER: MODEL}
# A module has the first of these roles that one of its exports has.
_PRECEDENCE = (COMPONENT, HOOK, ADAPTER, STYLE, LOGIC)
_SCRIPT = frozenset({"typescript", "javascript"})
_STORY = ("*.stories.*", "*.story.*")
_STYLESHEET = frozenset({".css", ".scss", ".sass", ".less", ".styl"})
_CATALOGUE = frozenset({".po", ".pot", ".arb", ".xlf", ".xliff"})
_CATALOGUE_DATA = frozenset({".json", ".yaml", ".yml", ".properties", ".toml"})
_I18N_DIRECTORIES = frozenset(
    {"locales", "locale", "i18n", "l10n", "translations", "lang", "langs", "messages", "intl"}
)
_LOCALE = re.compile(r"^[a-z]{2,3}([-_][A-Za-z]{2,4})?$")


@dataclass(frozen=True)
class Defined:
    """A role a project defines (`roles.define`): files its patterns match, and its side."""

    name: str
    include: tuple[str, ...]
    exclude: tuple[str, ...] = ()
    side: str | None = None

    def matches(self, path: str) -> bool:
        return matches_any(path, self.include) and not matches_any(path, self.exclude)


@dataclass(frozen=True)
class Settings:
    """The `[roles]` configuration (SPEC §14)."""

    min_files: int = 6
    min_minority: int = 2
    neutral: tuple[str, ...] = (TYPES, TEST, STORY, I18N)
    io_modules: tuple[re.Pattern[str], ...] = ()
    defined: tuple[Defined, ...] = ()

    def side(self, role: str) -> str | None:
        """The side a role counts on in a directory: `view`, `model`, the role itself for one
        on neither, or ``None`` for a neutral role."""
        named = next((item.side for item in self.defined if item.name == role), None)
        side = named or SIDES.get(role, role)
        return None if role in self.neutral or side == "neutral" else side


def settings_of(config: Config) -> Settings:
    """The role settings from configuration."""
    roles: Mapping[str, Any] = config.values["roles"]  # Any: TOML values, validated on load
    return Settings(
        min_files=int(roles["min_files"]),
        min_minority=int(roles["min_minority"]),
        neutral=tuple(roles["neutral"]),
        io_modules=tuple(re.compile(pattern) for pattern in roles["io_modules"]),
        defined=tuple(_defined(entry) for entry in roles["define"]),
    )


def _defined(entry: Mapping[str, Any]) -> Defined:  # Any: a table read from TOML, validated
    side = entry.get("side")
    return Defined(
        str(entry["name"]),
        tuple(entry["include"]),
        tuple(entry.get("exclude", ())),
        None if side is None else str(side),
    )


@dataclass(frozen=True)
class FileRole:
    """A file's role, and for a script the roles of its exports."""

    path: str
    role: str
    exports: tuple[Export, ...] = ()
    code: bool = False  # production code, which counts towards a directory's size


def classify(file: ClassifiedFile, source: str | None, settings: Settings) -> FileRole | None:
    """The role of one file, or ``None`` when it has none. `source` is the text of a production
    code file."""
    category = file.category
    if category is Category.TEST:
        return FileRole(file.path, TEST)
    if category not in (Category.PRODUCTION, Category.NON_CODE):
        return None
    if category is Category.NON_CODE or source is None:
        named = _named(file.path, settings)
        return FileRole(file.path, named) if named is not None else _data_role(file.path)
    return _code_role(file, source, settings)


def _code_role(file: ClassifiedFile, source: str, settings: Settings) -> FileRole | None:
    named = _named(file.path, settings)
    exports = () if named == STORY else _exports(file, source, settings)
    role = named or _own_role(file, exports)
    return None if role is None else FileRole(file.path, role, exports, code=True)


def _named(path: str, settings: Settings) -> str | None:
    """A story, or a role the project defines for the path."""
    if matches_any(path, _STORY):
        return STORY
    return next((item.name for item in settings.defined if item.matches(path)), None)


def _data_role(path: str) -> FileRole | None:
    """A stylesheet or a message catalogue."""
    if _suffix(path) in _STYLESHEET:
        return FileRole(path, STYLE)
    return FileRole(path, I18N) if is_catalogue(path) else None


def is_catalogue(path: str) -> bool:
    """A translation file, or a file below a directory of translations that a locale names
    (`locales/nl.json`, `i18n/nl/taxes.ts`)."""
    suffix = _suffix(path)
    if suffix in _CATALOGUE:
        return True
    readable = suffix in _CATALOGUE_DATA or suffix in (".ts", ".js")
    return readable and any(_LOCALE.match(part) for part in _below_translations(path))


def _below_translations(path: str) -> list[str]:
    """The directory names and the file stem below the first directory of translations."""
    pure = PurePosixPath(path)
    parts = [*pure.parts[:-1], pure.name.split(".")[0]]
    start = next(
        (index for index, part in enumerate(parts[:-1]) if part.lower() in _I18N_DIRECTORIES),
        None,
    )
    return [] if start is None else parts[start + 1 :]


def _is_script(file: ClassifiedFile) -> bool:
    return file.language is not None and file.language.name in _SCRIPT


def _exports(file: ClassifiedFile, source: str, settings: Settings) -> tuple[Export, ...]:
    """The exports of a script with their roles; none for a catalogue or a declaration file."""
    if file.language is None or not _is_script(file):
        return ()
    if is_catalogue(file.path) or file.path.endswith(".d.ts"):
        return ()
    module = SourceModule(file.path, file.language.name, source)
    return tuple(javascript.exports(module, settings.io_modules))


def _own_role(file: ClassifiedFile, exports: tuple[Export, ...]) -> str | None:
    """A script's role from its exports. A barrel, which only forwards other modules' exports,
    has none."""
    if not _is_script(file):
        return None
    if is_catalogue(file.path):
        return I18N
    if file.path.endswith(".d.ts"):
        return TYPES
    return role_of_exports(exports) if exports else None


def role_of_exports(exports: tuple[Export, ...]) -> str:
    """The first of component, hook, adapter, style and logic that an export has; `types` when
    the module exports nothing else."""
    roles = {item.role for item in exports}
    return next((role for role in _PRECEDENCE if role in roles), TYPES)


def _suffix(path: str) -> str:
    return PurePosixPath(path).suffix.lower()
