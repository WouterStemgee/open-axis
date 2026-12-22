"""Manual security and reliability findings (SPEC §9.3.1): what a reviewer found by hand.

They are kept in `.open-axis/findings.jsonl`, committed beside the triage ledger, and listed with
the tools' findings under the rule `<model>/manual`. Each has its own identifier, so its
fingerprint survives edits around it; it follows its first line when lines move, and stays where
it was when that line changed. Its severity comes from the reviewer's Impact and Exploitability
labels, and its status starts as `REFINED`. It is resolved through triage, or when its file is
removed.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from open_axis.core import files
from open_axis.core.findings import Finding, Location, Rule, fingerprint, folded, quoted, register
from open_axis.security.scanners import LinesOf
from open_axis.triage.triage import LABELS, Decision, derived_severity

FILE = Path(".open-axis") / "findings.jsonl"
MODELS = ("security", "reliability")
TITLE_LIMIT = 200

for _model in MODELS:
    register(
        Rule(
            f"{_model}/manual",
            _model,
            "Manual finding",
            "A finding a reviewer recorded by hand with `open-axis findings add`.",
            "Read the reviewer's title and remark; fix the code, or triage the finding.",
        )
    )


class ManualFindingError(ValueError):
    """A manual finding that cannot be recorded."""


@dataclass(frozen=True)
class ManualFinding:
    """One recorded finding."""

    id: str
    model: str
    title: str
    path: str
    line: int
    end_line: int
    anchor: str  # a hash of the first flagged line, to follow it when lines move
    impact: str
    exploitability: str
    actor: str
    timestamp: str
    cwe: tuple[int, ...] = field(default=())

    @property
    def rule(self) -> str:
        return f"{self.model}/manual"

    @property
    def fingerprint(self) -> str:
        return fingerprint("manual", self.model, self.id)


@dataclass(frozen=True)
class Draft:
    """What a reviewer gives: where, what, and their Impact and Exploitability labels."""

    model: str
    path: str
    line: int
    end_line: int
    title: str
    impact: str
    exploitability: str
    cwe: tuple[int, ...] = ()


def create(lines: Sequence[str] | None, draft: Draft, actor: str, timestamp: str) -> ManualFinding:
    """A manual finding from a draft, checked against the file's lines."""
    lines = _checked(draft, lines)
    return ManualFinding(
        id=uuid.uuid4().hex,
        model=draft.model,
        title=draft.title.strip(),
        path=draft.path,
        line=draft.line,
        end_line=draft.end_line,
        anchor=_anchor(lines[draft.line - 1]),
        impact=draft.impact.upper(),
        exploitability=draft.exploitability.upper(),
        actor=actor,
        timestamp=timestamp,
        cwe=draft.cwe,
    )


def _checked(draft: Draft, lines: Sequence[str] | None) -> Sequence[str]:
    if draft.model not in MODELS:
        raise ManualFindingError(f"manual findings are for {' or '.join(MODELS)}")
    if lines is None:
        raise ManualFindingError(f"no readable file {draft.path} in the repository")
    if not 1 <= draft.line <= draft.end_line <= len(lines):
        raise ManualFindingError(f"lines {draft.line}-{draft.end_line} are not in {draft.path}")
    if not draft.title.strip() or len(draft.title) > TITLE_LIMIT:
        raise ManualFindingError(f"a title of 1 to {TITLE_LIMIT} characters is needed")
    labels = (draft.impact.upper(), draft.exploitability.upper())
    if not all(label in LABELS for label in labels):
        raise ManualFindingError(f"impact and exploitability are one of {', '.join(LABELS)}")
    return lines


def decision(finding: ManualFinding, remark: str | None) -> Decision:
    """The ledger event that records the reviewer's labels: the finding starts `REFINED`."""
    return Decision(
        fingerprint=finding.fingerprint,
        rule=finding.rule,
        status="REFINED",
        actor=finding.actor,
        timestamp=finding.timestamp,
        remark=remark,
        impact=finding.impact,
        exploitability=finding.exploitability,
    )


def append(repo: Path, finding: ManualFinding) -> None:
    """Add a finding to the file, never through a symbolic link."""
    record = asdict(finding) | {"cwe": list(finding.cwe)}
    try:
        files.append(repo, FILE, json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
    except files.UnsafePathError as error:
        raise ManualFindingError(str(error)) from error


def read(repo: Path) -> list[ManualFinding]:
    """Every recorded finding; malformed lines are skipped."""
    lines = (files.read(repo, FILE) or b"").split(b"\n")
    return [entry for line in lines if (entry := _parse(line)) is not None]


def _parse(line: bytes) -> ManualFinding | None:
    """One recorded finding, or ``None`` when a field is missing or has another type or value
    than `create` writes."""
    try:
        data = json.loads(line.decode("utf-8"))
        entry = ManualFinding(
            **{key: data[key] for key in (*_TEXTS, *_LINES)},
            cwe=tuple(int(item) for item in data["cwe"]),
        )
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return None
    return entry if _is_valid(entry) else None


_TEXTS = (
    "id",
    "model",
    "title",
    "path",
    "anchor",
    "impact",
    "exploitability",
    "actor",
    "timestamp",
)
_LINES = ("line", "end_line")


def _is_typed(entry: ManualFinding) -> bool:
    texts = all(isinstance(getattr(entry, key), str) for key in _TEXTS)
    return texts and all(type(getattr(entry, key)) is int for key in _LINES)


def _is_valid(entry: ManualFinding) -> bool:
    return (
        _is_typed(entry)
        and 1 <= entry.line <= entry.end_line
        and entry.model in MODELS
        and {entry.impact, entry.exploitability} <= set(LABELS)
    )


def findings(entries: Sequence[ManualFinding], model: str, lines_of: LinesOf) -> list[Finding]:
    """The findings of one model whose file still exists, located in its current lines."""
    found = []
    for entry in entries:
        lines = lines_of(entry.path) if entry.model == model else None
        if lines is None:
            continue
        start = _located(entry, lines)
        found.append(
            Finding(
                fingerprint=entry.fingerprint,
                rule=entry.rule,
                model=model,
                prop=None,
                severity=derived_severity(entry.impact, entry.exploitability),
                location=Location(entry.path, start, start + entry.end_line - entry.line),
                message=quoted(folded(entry.title)[:TITLE_LIMIT]) or entry.rule,
                cwe=entry.cwe,
                tool="manual",
            )
        )
    return found


def _located(entry: ManualFinding, lines: Sequence[str]) -> int:
    """The line the finding starts on now: its recorded line if unchanged, else the nearest line
    with the same text, else its recorded line (within the file)."""
    if 1 <= entry.line <= len(lines) and _anchor(lines[entry.line - 1]) == entry.anchor:
        return entry.line
    same = [index + 1 for index, text in enumerate(lines) if _anchor(text) == entry.anchor]
    if same:
        return min(same, key=lambda number: (abs(number - entry.line), number))
    return max(1, min(entry.line, len(lines) - (entry.end_line - entry.line)))


def _anchor(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:16]
