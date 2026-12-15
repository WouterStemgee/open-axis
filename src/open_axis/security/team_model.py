"""Team security models: a team's own CWE-to-category mapping in the repository (SPEC §9.3.2).

`security.model_file` names a JSON file with the model's name, its source, its categories and the
categories of each CWE. Open Axis ships no mapping that no one publishes (such as PCI DSS); a team
that holds one, for example from its scanner vendor, uses it here. The file is repository content:
it is read with size limits, its identifiers are checked, and its free text (the source and the
category titles) reaches output only quoted and capped (SPEC §16). CWEs it does not list inherit
along the Research Concepts view, as in the shipped models.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from open_axis.core.config import Config, ConfigError
from open_axis.core.findings import quoted
from open_axis.security.security_models import CategoryModel, shipped

KEY = "security.model_file"
MAX_BYTES = 1_000_000
MAX_CATEGORIES = 200
MAX_CWES = 5_000
_FIELDS = {"model", "source", "categories", "cwe", "license"}
_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_CATEGORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
_CWE = re.compile(r"[1-9][0-9]{0,5}")


def model_for(config: Config, kind: str, repo: Path) -> CategoryModel:
    """The model that categorises `kind` findings: a team model for security when one is
    configured, else the shipped model the configuration names."""
    path = str(config.get("security", "model_file") or "") if kind == "security" else ""
    return load(repo, path) if path else shipped(str(config.get(kind, "model")))


def load(repo: Path, relative: str) -> CategoryModel:
    """A team model file, checked; a `ConfigError` names what is wrong."""
    target = _inside(repo, relative)
    return _loaded(str(target), target.stat().st_mtime_ns)


@cache
def _loaded(target: str, _modified: int) -> CategoryModel:
    data = _read(Path(target))
    categories = _categories(data["categories"])
    return CategoryModel(
        _name(data["model"]),
        quoted(_text("source", data["source"])) or "",
        {identifier: quoted(title) or "" for identifier, title in categories.items()},
        _Mapping(categories).of(data["cwe"]),
        inherits=True,
    )


def _inside(repo: Path, relative: str) -> Path:
    """The file, confined to the repository (SPEC §16)."""
    root = repo.resolve()
    target = (root / relative).resolve()
    if Path(relative).is_absolute() or not target.is_relative_to(root):
        raise ConfigError(f"{KEY}: {relative} is outside the repository")
    if not target.is_file():
        raise ConfigError(f"{KEY}: {relative} is not a file")
    return target


def _read(target: Path) -> dict[str, Any]:  # Any: JSON, checked field by field below
    if target.stat().st_size > MAX_BYTES:
        raise ConfigError(f"{KEY}: larger than {MAX_BYTES} bytes")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise ConfigError(f"{KEY}: not a JSON file ({type(error).__name__})") from error
    return _shaped(data)


def _shaped(data: Any) -> dict[str, Any]:  # Any: JSON
    """An object with the required fields and no others."""
    if not isinstance(data, dict) or not {"model", "source", "categories", "cwe"} <= set(data):
        raise ConfigError(f"{KEY}: expected an object with model, source, categories and cwe")
    if unknown := sorted(set(data) - _FIELDS):
        raise ConfigError(f"{KEY}: unknown field {unknown[0]!r}")
    return data


def _text(field: str, value: Any) -> str:  # Any: JSON
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{KEY}: {field} must be a non-empty string")
    return value


def _name(value: Any) -> str:  # Any: JSON
    if not _NAME.fullmatch(_text("model", value)):
        raise ConfigError(f"{KEY}: model must match {_NAME.pattern}")
    return str(value)


def _categories(value: Any) -> dict[str, str]:  # Any: JSON
    if not isinstance(value, dict) or not 0 < len(value) <= MAX_CATEGORIES:
        raise ConfigError(f"{KEY}: categories must map 1 to {MAX_CATEGORIES} identifiers to titles")
    return {_category(identifier): _title(identifier, title) for identifier, title in value.items()}


def _category(identifier: str) -> str:
    if not _CATEGORY.fullmatch(identifier):
        raise ConfigError(f"{KEY}: category {identifier[:40]!r} needs an identifier and a title")
    return identifier


def _title(identifier: str, title: Any) -> str:  # Any: JSON
    if not isinstance(title, str) or not title.strip():
        raise ConfigError(f"{KEY}: category {identifier[:40]!r} needs an identifier and a title")
    return title


class _Mapping:
    """CWE numbers and the categories of the file they belong to."""

    def __init__(self, categories: dict[str, str]) -> None:
        self._categories = categories

    def of(self, value: Any) -> dict[str, tuple[str, ...]]:  # Any: JSON
        if not isinstance(value, dict) or not 0 < len(value) <= MAX_CWES:
            raise ConfigError(f"{KEY}: cwe must map 1 to {MAX_CWES} CWE numbers to categories")
        return {_cwe(key): self._named(key, listed) for key, listed in value.items()}

    def _named(self, key: str, listed: Any) -> tuple[str, ...]:  # Any: JSON
        if not _is_names(listed) or not set(listed) <= set(self._categories):
            raise ConfigError(f"{KEY}: cwe {key[:40]!r} must list categories the file defines")
        return tuple(identifier for identifier in self._categories if identifier in listed)


def _is_names(value: Any) -> bool:  # Any: JSON
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) for item in value)


def _cwe(key: str) -> str:
    number = key.removeprefix("CWE-")
    if not _CWE.fullmatch(number):
        raise ConfigError(f"{KEY}: {key[:40]!r} is not a CWE number")
    return number
