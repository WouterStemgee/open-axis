"""Static reports from snapshots (SPEC §9.6.3): one repository with its trends, or an overview of
several repositories with a library inventory. HTML (self-contained: inline styles and SVG, no
scripts) or Markdown. Every value from a snapshot is escaped: snapshots may come from elsewhere."""

from __future__ import annotations

import html
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import pairwise
from typing import Any

from open_axis import __version__
from open_axis.core.rating import PERCENT, display, rating_text, stars
from open_axis.reports.objectives import trend
from open_axis.reports.report_figures import graph, treemap

MODELS = ("maintainability", "architecture", "security", "reliability", "open_source")
TITLES = {
    "maintainability": "Maintainability",
    "architecture": "Architecture",
    "security": "Security",
    "reliability": "Reliability",
    "open_source": "Open-source health",
}


def rating_of(snapshot: dict[str, Any], model: str) -> float | None:
    ratings = snapshot.get("ratings") or {}
    if model == "maintainability":
        value = ratings.get("maintainability")
    else:
        value = (ratings.get(model) or {}).get("rating")
    return float(value) if isinstance(value, (int, float)) else None


def _stars(value: float | None) -> str:
    return "not measured" if value is None else f"{display(value)} ({stars(value)}★)"


def _model_text(snapshot: dict[str, Any], model: str) -> str:
    """A model's rating; a partial one names the dimensions it leaves out, as `ratings` does."""
    value = rating_of(snapshot, model)
    if value is None or model != "open_source":  # the one model with a partial rating
        return _stars(value)
    missing = snapshot["ratings"][model].get("not_measured")
    return rating_text(value, map(str, missing) if isinstance(missing, list) else ())


def _open(snapshot: dict[str, Any], model: str, severities: Sequence[str]) -> int:
    counts = (snapshot.get("findings") or {}).get(model) or {}
    if not isinstance(counts, dict):
        return 0
    return sum(
        _count(count)
        for status, by_severity in counts.items()
        if status in _OPEN and isinstance(by_severity, dict)
        for severity, count in by_severity.items()
        if severity in severities
    )


_OPEN = ("RAW", "REFINED", "WILL_FIX", "null")  # `null`: open-source findings have no status


def _count(value: Any) -> int:
    """A count from a snapshot, which may come from elsewhere: anything else is 0."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def by_repository(snapshots: Sequence[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Snapshots per repository, keyed by its name. Repositories are told apart by their root
    commit (`repository_id`), so two that share a folder name are labelled with it."""
    identities = _identities(snapshots)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in snapshots:
        groups.setdefault(_identity(item, identities), []).append(item)
    names = Counter(name for name, _ in groups)
    return {_label(key, names): items for key, items in sorted(groups.items())}


def _repository(snapshot: dict[str, Any]) -> str:
    return str(snapshot.get("repository") or "repository")


def _identities(snapshots: Sequence[dict[str, Any]]) -> dict[str, set[str]]:
    """The root commits recorded under each repository name."""
    identities: dict[str, set[str]] = defaultdict(set)
    for item in snapshots:
        if item.get("repository_id"):
            identities[_repository(item)].add(str(item["repository_id"]))
    return identities


def _identity(snapshot: dict[str, Any], identities: dict[str, set[str]]) -> tuple[str, str]:
    """A snapshot's repository name and root commit. A snapshot without a root commit (from a
    shallow clone) belongs to the one repository of its name that has one."""
    name = _repository(snapshot)
    identity = str(snapshot.get("repository_id") or "")
    known = identities.get(name, set())
    if not identity and len(known) == 1:
        identity = next(iter(known))
    return name, identity


def _label(key: tuple[str, str], names: Counter[str]) -> str:
    """A repository's name, with its root commit when another repository shares the name."""
    name, identity = key
    return f"{name} ({identity[:8]})" if names[name] > 1 and identity else name


def ordered(snapshots: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Snapshots by commit time, oldest first: as instants, so commits made in different time
    zones sort correctly; snapshots without a readable date first."""
    return sorted(snapshots, key=_moment)


def _moment(snapshot: dict[str, Any]) -> tuple[datetime, str]:
    return (_instant(snapshot.get("committed_at")), str(snapshot["revision"]))


_NO_DATE = datetime.min.replace(tzinfo=UTC)


def _instant(value: Any) -> datetime:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return _NO_DATE
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Table:
    title: str
    header: tuple[str, ...]
    rows: Sequence[tuple[str, ...]]


@dataclass(frozen=True)
class Document:
    title: str
    subtitle: str
    tables: list[Table]
    charts: list[tuple[str, list[float | None], list[str]]]  # title, values, labels
    # Static SVG figures for HTML: title and markup; Markdown shows their tables instead.
    figures: list[tuple[str, str]] = field(default_factory=list)


def repository_report(history: Sequence[dict[str, Any]]) -> Document:
    """One repository: its latest ratings and objectives, with trends over the history."""
    snapshots = ordered(history)
    latest, previous = snapshots[-1], snapshots[-2] if len(snapshots) > 1 else None
    tables = [
        _ratings_table(latest, previous),
        _objectives_table(latest, previous),
        _properties_table(latest),
        _findings_table(latest),
        *_structure_tables(latest),
        *_process(snapshots),
    ]
    subtitle = (
        f"{latest.get('repository', '')} at {str(latest['revision'])[:12]}"
        f" ({latest.get('committed_at') or 'no commit date'}), {len(snapshots)} snapshot(s)"
    )
    figures = _figures(latest)
    return Document("Open Axis report", subtitle, tables, _rating_charts(snapshots), figures)


def _structure_tables(latest: Record) -> list[Table]:
    """The components with their LOC, rating, open findings and riskiest files, and the lines
    between them (SPEC §9.6.3); none for a snapshot without its structure."""
    shape = latest.get("structure")
    if not shape:
        return []
    components = Table(
        "Components",
        ("Component", "LOC", "Maintainability", "Open findings", "Files with the most findings"),
        [
            (
                str(item["name"]),
                str(item["loc"]),
                _stars(item.get("maintainability")),
                str(item["open_findings"]),
                ", ".join(f"{file['path']} ({file['open_findings']})" for file in item["files"]),
            )
            for item in sorted(shape["components"], key=lambda item: (-item["loc"], item["name"]))
        ],
    )
    lines = Table(
        "Dependencies between components",
        ("From", "To", "References"),
        [
            (str(line["source"]), str(line["target"]), str(line["weight"]))
            for line in shape["lines"]
        ],
    )
    return [components, lines]


def _figures(latest: Record) -> list[tuple[str, str]]:
    shape = latest.get("structure")
    if not shape or not shape["components"]:
        return []
    return [
        ("Code map: components by LOC, coloured by maintainability", treemap(shape["components"])),
        ("Dependencies between components", graph(shape["components"], shape["lines"])),
    ]


Record = dict[str, Any]  # one snapshot as read from disk


def _ratings_table(latest: Record, previous: Record | None) -> Table:
    rated = latest.get("ratings") or {}
    return Table(
        "Ratings",
        ("Model", "Rating", "Change"),
        [
            (TITLES[model], _model_text(latest, model), _change(previous, latest, model))
            for model in MODELS
            if model == "maintainability" or model in rated
        ],
    )


def _objectives_table(latest: Record, previous: Record | None) -> Table:
    before = (previous or {}).get("objectives") or {}
    return Table(
        "Objectives",
        ("Objective", "Target", "Value", "Status", "Trend"),
        [
            (
                name.replace("_", " "),
                str(item.get("target")),
                _value(item.get("value")),
                str(item.get("status")),
                trend(before.get(name), item) if previous else "",
            )
            for name, item in sorted((latest.get("objectives") or {}).items())
        ],
    )


def _properties_table(latest: Record) -> Table:
    properties = (latest.get("ratings") or {}).get("properties") or {}
    return Table(
        "Maintainability properties",
        ("Property", "Rating", "Risk profile (% of code: low, moderate, high, very high)"),
        [
            (
                name.replace("_", " "),
                _stars(values.get("rating")),
                _profile(values.get("risk_profile")),
            )
            for name, values in sorted(properties.items())
        ],
    )


_LEVELS = ("critical", "high", "medium", "low")


def _findings_table(latest: Record) -> Table:
    return Table(
        "Open findings",
        ("Model", "Critical", "High", "Medium", "Low"),
        [
            (model, *(str(_open(latest, model, (level,))) for level in _LEVELS))
            for model in sorted(latest.get("findings") or {})
        ],
    )


def _rating_charts(
    snapshots: Sequence[Record],
) -> list[tuple[str, list[float | None], list[str]]]:
    """A trend chart per model rated in at least one snapshot, when there are several."""
    if len(snapshots) < 2:  # noqa: PLR2004 - a trend needs two points
        return []
    labels = [str(item["revision"])[:8] for item in snapshots]
    series = {model: [rating_of(item, model) for item in snapshots] for model in MODELS}
    return [
        (TITLES[model], values, labels)
        for model, values in series.items()
        if any(value is not None for value in values)
    ]


def _process(snapshots: Sequence[dict[str, Any]]) -> list[Table]:
    """Process signals (SPEC §9.3.5): open findings per snapshot, findings that are new,
    recurring or resolved since the previous snapshot, and the time to resolve."""
    resolution = _resolution(snapshots[-1])
    models = _finding_models(snapshots)
    if not models:
        return [resolution] if resolution.rows else []
    return [_over_time(snapshots, models), _activity_table(snapshots, models), resolution]


def _resolution(latest: dict[str, Any]) -> Table:
    resolve = latest.get("time_to_resolve_days") or {}
    return Table(
        "Time to resolve (median days, from the triage ledger)",
        ("Model", "Days"),
        [(model, f"{days}") for model, days in sorted(resolve.items())],
    )


def _finding_models(snapshots: Sequence[dict[str, Any]]) -> list[str]:
    """The models that any snapshot records open findings of."""
    return sorted({model for item in snapshots for model in item.get("open_findings") or {}})


def _over_time(snapshots: Sequence[dict[str, Any]], models: list[str]) -> Table:
    return Table(
        "Open findings over time",
        ("Snapshot", *models),
        [(str(item["revision"])[:8], *_open_counts(item, models)) for item in snapshots],
    )


def _open_counts(snapshot: dict[str, Any], models: list[str]) -> list[str]:
    found = snapshot.get("open_findings") or {}
    return [str(len(found.get(model, []))) for model in models]


def _activity_table(snapshots: Sequence[dict[str, Any]], models: list[str]) -> Table:
    """The finding activity of every model, in snapshot order."""
    revisions = [item["revision"] for item in snapshots]
    rows = sorted(
        (row for model in models for row in _activity(snapshots, model)),
        key=lambda row: revisions.index(row[0]),
    )
    return Table(
        "Finding activity",
        ("Snapshot", "Model", "New", "Recurring", "Still open", "Resolved"),
        [(revision[:8], *rest) for revision, *rest in rows],
    )


def _activity(snapshots: Sequence[dict[str, Any]], model: str) -> list[tuple[str, ...]]:
    """Per snapshot after the first: findings first seen (new), open again after they were
    resolved (recurring, SPEC §9.3.5), still open, and resolved since the previous snapshot."""
    rows: list[tuple[str, ...]] = []
    resolved_before: set[str] = set()
    for previous, latest in pairwise(snapshots):
        before, after = _fingerprints(previous, model), _fingerprints(latest, model)
        appeared = after - before
        recurring = appeared & resolved_before
        rows.append(
            (
                str(latest["revision"]),
                model,
                str(len(appeared - recurring)),
                str(len(recurring)),
                str(len(after & before)),
                str(len(before - after)),
            )
        )
        resolved_before |= before - after
    return rows


def _fingerprints(snapshot: dict[str, Any], model: str) -> set[str]:
    found = (snapshot.get("open_findings") or {}).get(model) or []
    return {item for item in found if isinstance(item, str)} if isinstance(found, list) else set()


def _difference(previous: dict[str, Any] | None, latest: dict[str, Any]) -> float | None:
    """The maintainability rating change; ``None`` unless both snapshots have a rating."""
    before = rating_of(previous, "maintainability") if previous else None
    after = rating_of(latest, "maintainability")
    if before is None or after is None:
        return None
    return round(float(display(after)) - float(display(before)), 1)  # as shown, truncated


def _change(previous: dict[str, Any] | None, latest: dict[str, Any], model: str) -> str:
    """The change of a rating as shown: truncated to one decimal on both sides (SPEC §9.6.1)."""
    if previous is None:
        return ""
    before, after = rating_of(previous, model), rating_of(latest, model)
    if before is None or after is None:
        return ""
    difference = float(display(after)) - float(display(before))
    return "unchanged" if difference == 0 else f"{difference:+.1f}"


def _value(value: Any) -> str:
    if value is None:
        return "not measured"
    if isinstance(value, float):
        return display(value)
    return str(value)


def _profile(profile: Any) -> str:
    if not isinstance(profile, dict):
        return ""
    above = [_number(profile.get(key)) for key in ("moderate", "high", "very_high")]
    return " / ".join(f"{share:.0f}" for share in (max(0.0, PERCENT - sum(above)), *above))


def _number(value: Any) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def overview(latest_by_repository: dict[str, list[dict[str, Any]]]) -> Document:
    """Several repositories: ratings, objective progress, critical and high findings, improving
    and declining systems, hotspots and the library inventory."""
    summaries = [
        _summary(name, ordered(history)) for name, history in sorted(latest_by_repository.items())
    ]
    return Document(
        "Open Axis overview",
        f"{len(latest_by_repository)} repositories",
        [*_summary_tables(summaries), library_inventory(latest_by_repository)],
        [],
    )


def _summary_tables(summaries: list[_Summary]) -> list[Table]:
    rows = sorted((item.row for item in summaries), key=lambda row: (row[1], row[0]))
    attention = [(item.name, str(item.severe)) for item in summaries if item.severe]
    return [
        Table("Repositories", _OVERVIEW_COLUMNS, rows),
        Table("Systems with critical or high findings", ("Repository", "Open"), attention),
        Table(
            "Improving and declining",
            ("Repository", "Direction", "Maintainability"),
            _movement(summaries),
        ),
        Table(
            "Hotspots: change activity and quality change",
            ("Repository", "Commits (90 days)", "Change"),
            _hotspots(summaries),
        ),
    ]


def _movement(summaries: list[_Summary]) -> list[tuple[str, ...]]:
    """The repositories whose maintainability changed in its truncated rating."""
    return [
        (item.name, "improving" if item.change > 0 else "declining", f"{item.change:+.1f}")
        for item in summaries
        if item.change
    ]


def _hotspots(summaries: list[_Summary]) -> list[tuple[str, ...]]:
    """The repositories by change activity, most active first."""
    rows = [
        (item.name, str(item.activity), "" if item.change is None else f"{item.change:+.1f}")
        for item in summaries
    ]
    return sorted(rows, key=lambda row: -int(row[1]))


_OVERVIEW_COLUMNS = (
    "Repository",
    "Metadata",
    *(TITLES[model] for model in MODELS),
    "Objectives met",
    "Critical/high",
)


@dataclass(frozen=True)
class _Summary:
    """One repository's line in the overview, and what the other tables take from it."""

    name: str
    row: tuple[str, ...]
    severe: int
    change: float | None
    activity: int


def _summary(name: str, snapshots: Sequence[dict[str, Any]]) -> _Summary:
    latest, previous = snapshots[-1], snapshots[-2] if len(snapshots) > 1 else None
    objectives = latest.get("objectives") or {}
    met = sum(1 for item in objectives.values() if item.get("status") == "met")
    severe = sum(
        _open(latest, model, ("critical", "high"))
        for model in ("security", "reliability", "open-source")
    )
    row = (
        name,
        _metadata(latest),
        *(_model_text(latest, model) for model in MODELS),
        f"{met}/{len(objectives)}",
        str(severe),
    )
    activity = _count((latest.get("activity") or {}).get("commits_90_days"))
    return _Summary(name, row, severe, _difference(previous, latest), activity)


def library_inventory(latest_by_repository: dict[str, list[dict[str, Any]]]) -> Table:
    """Every dependency with the repositories and versions that use it, for incident response."""
    users: dict[str, set[str]] = defaultdict(set)
    for name, history in latest_by_repository.items():
        for dependency in ordered(history)[-1].get("dependencies") or []:
            # Qualifiers and subpath are not part of the version.
            purl = str(dependency.get("purl", "")).split("?", 1)[0].split("#", 1)[0]
            # Names are percent-encoded in a package URL, so `@` only precedes the version.
            package, separator, version = purl.rpartition("@")
            if not separator:
                package, version = purl, ""
            users[package or purl].add(f"{name} {version}".strip())
    return Table(
        "Library inventory",
        ("Package", "Used by (repository and version)"),
        [(package, ", ".join(sorted(found))) for package, found in sorted(users.items())],
    )


# -- rendering ---------------------------------------------------------------------------------


def markdown(document: Document) -> str:
    """The document as Markdown. Every value is escaped, so text from a snapshot can never become
    a link, an image or markup."""
    lines = [f"# {_cell(document.title)}", "", _line(_cell(document.subtitle)), ""]
    for title, values, labels in document.charts:
        points = ", ".join(
            f"{_cell(label)}: {'n/a' if value is None else f'{display(value)}'}"
            for value, label in zip(values, labels, strict=True)
        )
        lines += [f"**{_cell(title)} trend:** {points}", ""]
    for table in document.tables:
        lines += [f"## {_cell(table.title)}", ""]
        if not table.rows:
            lines += ["None.", ""]
            continue
        lines.append("| " + " | ".join(_cell(item) for item in table.header) + " |")
        lines.append("|" + "---|" * len(table.header))
        lines += ["| " + " | ".join(_cell(item) for item in row) + " |" for row in table.rows]
        lines.append("")
    lines.append(f"Generated by Open Axis {__version__}.")
    return "\n".join(lines) + "\n"


_MARKDOWN = re.compile(r"([\\`*_\[\]|~])")
_AUTOLINK = re.compile(r"(?i)(://|www\.)")


def _cell(text: str) -> str:
    """Plain text in Markdown: HTML is escaped, and so is every character that could start a
    link, an image, code or emphasis; `://`, `www.` and `@` are broken so no autolink forms, and
    every kind of line break becomes a space, so no value starts a new block."""
    flat = _LINE_BREAKS.sub(" ", text)
    escaped = _MARKDOWN.sub(r"\\\1", html.escape(flat, quote=False)).replace("@", "&#64;")
    return _AUTOLINK.sub(
        lambda match: match.group(1).replace(":", "&#58;").replace(".", "&#46;"), escaped
    )


_LINE_BREAKS = re.compile(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]")


def _line(text: str) -> str:
    """A paragraph that cannot open a block: a leading heading, list, quote or setext marker is
    escaped, and leading spaces (an indented code block) are dropped."""
    stripped = text.lstrip()
    numbered = re.match(r"^(\d+)([.)])", stripped)
    if numbered:
        return f"{numbered.group(1)}\\{numbered.group(2)}{stripped[numbered.end() :]}"
    return f"\\{stripped}" if stripped[:1] in ("#", ">", "-", "+", "=", "*") else stripped


def _metadata(snapshot: dict[str, Any]) -> str:
    """`project.metadata` as `key: value` pairs, which group the overview's rows."""
    metadata = snapshot.get("metadata")
    if not isinstance(metadata, dict):
        return ""
    return ", ".join(f"{key}: {value}" for key, value in sorted(metadata.items()))


_STYLE = (
    "body{font-family:system-ui,sans-serif;margin:2rem auto;max-width:72rem;color:#1b1b1b;"
    "padding:0 1rem}table{border-collapse:collapse;margin:0.5rem 0 1.5rem;width:100%}"
    "th,td{border-bottom:1px solid #d8d8d8;padding:0.35rem 0.6rem;text-align:left;"
    "vertical-align:top}th{background:#f3f3f3}h1{margin-bottom:0}p.sub{color:#555;margin-top:0.2rem}"
    "figure{display:inline-block;margin:0 1.5rem 1rem 0}figcaption{font-size:0.9rem;color:#333}"
    "footer{color:#777;font-size:0.85rem;margin-top:2rem}"
)


def render_html(document: Document) -> str:
    escape: Callable[[str], str] = html.escape
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{escape(document.title)}</title><style>{_STYLE}</style></head><body>",
        f'<h1>{escape(document.title)}</h1><p class="sub">{escape(document.subtitle)}</p>',
    ]
    for title, values, labels in document.charts:
        parts.append(
            f"<figure>{_sparkline(values, labels)}<figcaption>{escape(title)}</figcaption></figure>"
        )
    for title, svg in document.figures:
        parts.append(f"<figure>{svg}<figcaption>{escape(title)}</figcaption></figure>")
    for table in document.tables:
        parts.append(f"<h2>{escape(table.title)}</h2>")
        if not table.rows:
            parts.append("<p>None.</p>")
            continue
        head = "".join(f'<th scope="col">{escape(item)}</th>' for item in table.header)
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(cell)}</td>" for cell in row) + "</tr>"
            for row in table.rows
        )
        parts.append(f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>")
    parts.append(f"<footer>Generated by Open Axis {escape(__version__)}.</footer></body></html>")
    return "\n".join(parts) + "\n"


def _sparkline(values: list[float | None], labels: list[str]) -> str:
    """A small line chart of ratings 0.5 to 5.5, with a label per point for screen readers."""
    width, height, pad = 220, 60, 6
    step = (width - 2 * pad) / max(len(values) - 1, 1)
    points = [
        (pad + index * step, height - pad - (value - 0.5) / 5 * (height - 2 * pad))
        for index, value in enumerate(values)
        if value is not None
    ]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    description = ", ".join(
        f"{html.escape(label)}: {'n/a' if value is None else f'{display(value)}'}"
        for value, label in zip(values, labels, strict=True)
    )
    return (
        f'<svg width="{width}" height="{height}" role="img" aria-label="{description}">'
        f'<rect width="{width}" height="{height}" fill="#fafafa" stroke="#d8d8d8"/>'
        f'<polyline points="{line}" fill="none" stroke="#2f6f9f" stroke-width="2"/></svg>'
    )
