"""`open-axis findings add`, `findings --group-by` and `ratings --component/--technology`
(SPEC §12.4)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from open_axis.assessment.change import MODELS
from open_axis.assessment.queries import component_ratings, language_ratings
from open_axis.assessment.system import SystemResult
from open_axis.cli.cli_agent import CommandError
from open_axis.core import git
from open_axis.core.config import OPEN_SOURCE_DIMENSIONS
from open_axis.core.findings import UNTRIAGED_MODEL, Finding, resolve_id, short_id
from open_axis.core.rating import display, stars
from open_axis.reports import objectives, report
from open_axis.security import manual
from open_axis.triage import grouping
from open_axis.triage.triage import (
    LABELS,
    TriageError,
    history,
    now,
    quoted_decision,
    read,
    record,
)

# Every property a finding can have; security and reliability findings have none.
PROPERTIES = (
    *objectives.PROPERTIES,
    "file_roles",
    "file_name_casing",
    "code_breakdown",
    *OPEN_SOURCE_DIMENSIONS,
)


def at_least_one(text: str) -> int:
    """An option that counts something."""
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"expected a whole number of at least 1, not {text!r}")
    return int(text)


def listed(text: str) -> list[str]:
    """The items of a comma-separated option."""
    return [name.strip() for name in text.split(",") if name.strip()]


def _statuses(text: str) -> frozenset[str]:
    names = listed(text)
    if not names or not set(names) <= set(grouping.STATUSES):
        raise argparse.ArgumentTypeError(f"{text!r}: choose from {', '.join(grouping.STATUSES)}")
    return frozenset(names)


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register `findings`: which findings, how to show them, and `findings add`."""
    findings = commands.add_parser("findings", help="list findings of the whole system")
    findings.add_argument("--model", choices=MODELS)
    findings.add_argument("--property", choices=PROPERTIES, metavar="PROPERTY")
    findings.add_argument("--severity", choices=("low", "medium", "high", "critical"))
    findings.add_argument(
        "--status",
        type=_statuses,
        help=f"comma-separated: {', '.join(grouping.STATUSES)} (default: all except FIXED)",
    )
    _add_output(findings)
    _add_add(findings)


def _add_output(findings: argparse.ArgumentParser) -> None:
    findings.add_argument("--format", choices=("text", "json", "sarif"), default="text")
    findings.add_argument(
        "--limit", type=at_least_one, default=50, help="how many to show (default: %(default)s)"
    )
    findings.add_argument(
        "--rank",
        choices=("weight", "prioritized"),
        help="prioritized: what to do next first (default for text, SPEC §9.6.4); weight: by "
        "share of the code (default for json and sarif)",
    )
    findings.add_argument("--group-by", choices=grouping.GROUPS, help="group the findings")
    findings.add_argument(
        "--history",
        metavar="ID",
        help="print the triage history of a finding; the first digits of its id are enough",
    )


def rank(args: argparse.Namespace) -> str:
    """The order asked for. JSON and SARIF keep theirs: programs, and the diagnose skill, read
    them by weight."""
    return args.rank or ("prioritized" if args.format == "text" else "weight")


def _add_add(findings: argparse.ArgumentParser) -> None:
    actions = findings.add_subparsers(dest="action", metavar="action")
    add = actions.add_parser("add", help="record a manual security or reliability finding")
    add.add_argument("--model", choices=manual.MODELS, required=True)
    add.add_argument("--path", required=True, help="the file, relative to the repository")
    add.add_argument("--line", type=int, required=True)
    add.add_argument("--end-line", type=int, help="the last line (default: --line)")
    add.add_argument("--title", required=True, help="what is wrong, in one sentence")
    add.add_argument("--impact", type=str.upper, choices=LABELS, required=True)
    add.add_argument("--exploitability", type=str.upper, choices=LABELS, required=True)
    add.add_argument("--cwe", type=int, action="append", default=[], help="a CWE number")
    add.add_argument("--remark", help="context for whoever fixes it")


def add_subsets(ratings: argparse.ArgumentParser) -> None:
    """Register the subsets of `ratings`."""
    subset = ratings.add_mutually_exclusive_group()
    subset.add_argument("--component", help="the ratings of one top-level component")
    subset.add_argument("--technology", help="the ratings of one language")


def add(repo: Path, args: argparse.Namespace) -> int:
    """Record a manual finding and the reviewer's labels in the ledger."""
    path = Path(args.path).as_posix().removeprefix("./")
    draft = manual.Draft(
        model=args.model,
        path=path,
        line=args.line,
        end_line=args.end_line or args.line,
        title=args.title,
        impact=args.impact,
        exploitability=args.exploitability,
        cwe=tuple(dict.fromkeys(args.cwe)),
    )
    try:
        actor = git.author_identity(repo)
    except git.GitError as error:
        raise CommandError(
            "git has no author identity; set user.name and user.email, which the ledger "
            "records as the finding's author"
        ) from error
    try:
        finding = manual.create(_lines(repo, path), draft, actor, now())
        manual.append(repo, finding)
        record(repo, manual.decision(finding, args.remark), finding.model)
    except (manual.ManualFindingError, TriageError) as error:
        raise CommandError(str(error)) from error
    print(f"recorded {finding.rule} {finding.fingerprint} at {path}:{finding.line}")
    return 0


def _lines(repo: Path, path: str) -> list[str] | None:
    """The lines of a file of the repository, never through a symbolic link or outside it."""
    target = repo / path
    try:
        if target.is_symlink() or not target.resolve().is_relative_to(repo.resolve()):
            return None
        return target.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def print_history(repo: Path, identifier: str) -> None:
    """The triage decisions on a finding, as JSON; an empty list when there are none."""
    decisions = read(repo)
    found = resolve_id(identifier, (decision.fingerprint for decision in decisions))
    if found is None:
        print(f"open-axis: no triage decisions recorded for id {identifier}", file=sys.stderr)
    trail = [quoted_decision(decision) for decision in history(decisions, found or identifier)]
    print(json.dumps(trail, indent=2, sort_keys=True, ensure_ascii=False))


def print_findings(repo: Path, findings: Sequence[Finding], args: argparse.Namespace) -> None:
    """The first `--limit` findings in the requested format, and how many there are."""
    if args.group_by and args.format == "sarif":
        raise CommandError("--group-by gives text or JSON; SARIF has no groups")
    shown = findings[: args.limit]
    if args.group_by:
        _print_grouped(repo, shown, args.group_by, args.format)
    else:
        _print_list(repo, shown, args.format)
    left_out = f"{len(shown)} of {len(findings)} findings shown; --limit N shows more."
    if args.format == "text":
        print(f"\n{left_out}" if len(shown) < len(findings) else _count(len(findings)))
    elif len(shown) < len(findings):  # not in the output itself, which programs read
        print(f"open-axis: {left_out}", file=sys.stderr)


def _count(total: int) -> str:
    if not total:
        return "No findings."
    return "\n1 finding." if total == 1 else f"\n{total} findings."


def _print_list(repo: Path, findings: Sequence[Finding], output: str) -> None:
    if output == "sarif":
        print(report.render_sarif(findings), end="")
    elif output == "json":
        fixed = grouping.fixed_before(read(repo))
        data = [_with_activity(item, fixed) for item in findings]
        print(json.dumps(data, indent=2, sort_keys=True))
    else:
        for finding in findings:
            print(_line(finding))


def _line(finding: Finding) -> str:
    where = f"{finding.location.path}:{finding.location.start_line}"
    status = "-" if finding.model == UNTRIAGED_MODEL else finding.status
    identifier = short_id(finding.fingerprint)
    return f"{identifier} {finding.severity:<8} {status:<14} {where} {finding.message}"


def _print_grouped(repo: Path, findings: Sequence[Finding], by: str, output: str) -> None:
    """Findings in groups, as text or JSON; each JSON finding carries its activity."""
    fixed = grouping.fixed_before(read(repo))
    groups = grouping.grouped(findings, by, fixed)
    if output == "json":
        data = {
            "group_by": by,
            "groups": [
                {
                    "key": key,
                    "count": len(items),
                    "findings": [_with_activity(item, fixed) for item in items],
                }
                for key, items in groups
            ],
        }
        print(json.dumps(data, indent=2, sort_keys=True))
        return
    for key, items in groups:
        print(f"{key} ({len(items)})")
        for finding in items:
            print(f"  {_line(finding)}")


def _with_activity(finding: Finding, fixed: frozenset[str]) -> dict[str, Any]:
    return finding.to_dict() | {"activity": grouping.activity(finding, fixed)}


def ratings_subset(result: SystemResult, args: argparse.Namespace) -> dict[str, Any] | None:
    """The ratings of the component or technology asked for, or ``None`` when none was."""
    if args.component is not None:
        found = component_ratings(result.snapshot)
        name = args.component.strip("/") or args.component
        kind = "component"
    elif args.technology is not None:
        found = language_ratings(result.snapshot)
        name = next((key for key in found if key.lower() == args.technology.lower()), "")
        kind = "technology"
    else:
        return None
    if name not in found:
        known = ", ".join(sorted(found)) or "none"
        raise CommandError(f"no {kind} {getattr(args, kind)!r}; known: {known}")
    return {kind: name, **found[name]}


def subset_text(subset: dict[str, Any]) -> str:
    """A component's or technology's ratings as text."""
    kind = "component" if "component" in subset else "technology"
    overall = subset.get("maintainability")
    lines = [f"{kind} {subset[kind]}: maintainability {_shown(overall)}"]
    if "loc" in subset:
        lines.append(f"  lines of code: {subset['loc']}")
    for name, value in sorted((subset.get("sub_characteristics") or {}).items()):
        lines.append(f"  {name}: {_shown(value)}")
    for name, value in sorted((subset.get("properties") or {}).items()):
        lines.append(f"  {name}: {_shown(value)}")
    return "\n".join(lines) + "\n"


def _shown(value: float | None) -> str:
    return "not measured" if value is None else f"{display(value)} ({stars(value)}★)"
