"""License risk: SPDX expressions against the default classes or a team's policy (SPEC §9.5.2)."""

from __future__ import annotations

import fnmatch
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from open_axis.core.config import ConfigError
from open_axis.core.findings import quoted
from open_axis.open_source import spdx
from open_axis.open_source.risk.levels import RISKS

# Default license classes, following the published guidance (SPEC §9.5.2). Matched on SPDX
# identifiers by prefix, most specific first.
LICENSE_CLASSES: tuple[tuple[str, str], ...] = (
    ("AGPL-", "critical"),
    ("CC-BY-NC-ND", "high"),
    ("CC-BY-NC", "high"),
    ("CC-BY-SA", "high"),
    ("CC-BY-ND", "medium"),
    ("LGPL-", "low"),
    ("GPL-", "medium"),
    ("MPL-", "medium"),
    ("CDDL-", "low"),
    ("EPL-", "low"),
)
PERMISSIVE = frozenset(
    {
        "MIT",
        "MIT-0",
        "ISC",
        "0BSD",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "BSD-3-Clause-Clear",
        "Apache-2.0",
        "Apache-1.1",
        "Unlicense",
        "Zlib",
        "BSL-1.0",
        "CC0-1.0",
        "CC-BY-3.0",
        "CC-BY-4.0",
        "Python-2.0",
        "PSF-2.0",
        "X11",
        "PostgreSQL",
        "BlueOak-1.0.0",
        "WTFPL",
        "Artistic-2.0",
        "UPL-1.0",
        "NCSA",
    }
)


@dataclass(frozen=True)
class LicensePolicy:
    """Risk per license identifier: the default classes, or a team's own policy file, where an
    exact identifier wins and otherwise the first matching `*` pattern in file order."""

    licenses: Mapping[str, str] = field(default_factory=dict)
    unknown: str = "high"  # unknown licenses are high (SPEC §9.5.2)

    def risk_of(self, identifier: str) -> str:
        identifier = re.split(r"\s+WITH\s+", identifier, maxsplit=1, flags=re.IGNORECASE)[0]
        identifier = identifier.strip().removesuffix("+")
        if not self.licenses:
            return _default_risk(identifier, self.unknown)
        folded = {key.casefold(): risk for key, risk in self.licenses.items()}
        if identifier.casefold() in folded:
            return folded[identifier.casefold()]
        for pattern, risk in self.licenses.items():
            if fnmatch.fnmatchcase(identifier.casefold(), pattern.casefold()):
                return risk
        return self.unknown


DEFAULT_POLICY = LicensePolicy()


def _default_risk(identifier: str, unknown: str) -> str:
    bare = identifier.removesuffix("-only").removesuffix("-or-later")
    if identifier in PERMISSIVE or bare in PERMISSIVE:
        return "none"
    for prefix, risk in LICENSE_CLASSES:
        if identifier.upper().startswith(prefix.upper()):
            return risk
    return unknown


def load_policy(path: Path) -> LicensePolicy:
    """A license policy file: `unknown = "<risk>"` and a `[licenses]` table of SPDX identifiers or
    `*` patterns to risk levels."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"open_source.license_policy: cannot read {path}: {error}") from error
    licenses = data.get("licenses", {})
    unknown = data.get("unknown", "high")
    if not isinstance(licenses, dict) or not all(
        isinstance(key, str) and value in RISKS for key, value in licenses.items()
    ):
        raise ConfigError(
            "open_source.license_policy: [licenses] maps identifiers to "
            "none, low, medium, high or critical"
        )
    if unknown not in RISKS:
        raise ConfigError("open_source.license_policy: unknown must be a risk level")
    return LicensePolicy(dict(licenses), unknown)


def license_risk(expression: str | None, policy: LicensePolicy = DEFAULT_POLICY) -> str | None:
    """The risk of an SPDX license expression; `OR` takes the least restrictive choice and `AND`
    the most restrictive. ``None`` when no license is known (not measured)."""
    if not expression or not expression.strip():
        return None
    try:
        parsed = spdx.parse(expression)
    except spdx.SpdxError:
        return policy.risk_of(expression.strip())  # not an expression: an unknown identifier
    return RISKS[spdx.evaluate(parsed, lambda identifier: RISKS.index(policy.risk_of(identifier)))]


def shown_license(expression: str | None) -> str | None:
    """A license for agents and reports: a valid SPDX expression as it is, anything else quoted
    as third-party text (SPEC §16.5)."""
    if expression is None or _license_like(expression):
        return expression
    return quoted(expression)


def _license_like(expression: str) -> bool:
    """A short, valid SPDX expression of identifiers that look like licenses: with a version
    number, a `LicenseRef-`, or a known name. Prose arranged as an expression is not."""
    if len(expression) > _LICENSE_LIMIT or not spdx.is_valid(expression):
        return False
    return all(_identifier_like(name) for name in spdx.identifiers(expression))


def _identifier_like(name: str) -> bool:
    """A known license: a permissive one by name, a versioned member of a license family, or a
    `LicenseRef-`. Anything else, even well-formed, is shown quoted."""
    return (
        name in PERMISSIVE
        or name in _KNOWN_NAMES
        or bool(_FAMILY.fullmatch(name))
        or bool(re.fullmatch(r"(?:DocumentRef-[\w.-]{1,40}:)?LicenseRef-[\w.-]{1,40}", name))
    )


_KNOWN_NAMES = frozenset(
    {"Unlicense", "WTFPL", "PostgreSQL", "Ruby", "Vim", "JSON", "Beerware", "NCSA", "curl"}
)
# Versioned members of the license families the policy classifies, and other common ones.
_FAMILY = re.compile(
    r"(?:A|L)?GPL-[1-3]\.\d(?:-only|-or-later|\+)?"
    r"|(?:MPL|EPL|CDDL|EUPL|OSL|AFL|APSL|CPL|LPPL|OFL|Artistic|Python|PSF|ZPL|UPL|MS-PL|MS-RL)"
    r"-\d(?:\.\d+)*(?:-no-copyleft-exception|-RFN)?"
    r"|CC(?:0|-BY(?:-NC)?(?:-ND|-SA)?)-\d\.\d"
    r"|(?:Apache|BSD|BSL)-\d(?:\.\d)?(?:-Clause(?:-[A-Za-z]+)?)?"
)


_LICENSE_LIMIT = 300
