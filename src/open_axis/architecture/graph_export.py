"""The dependency graph for other tools: JSON, CSV or Graphviz DOT, between modules (code calls,
interface calls and data access) or between top-level components (SPEC §9.2.1)."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable

from open_axis import datastores
from open_axis.dependencies import DependencyGraph
from open_axis.maintainability.analysis import Snapshot
from open_axis.maintainability.components import communication_lines

FORMATS = ("json", "csv", "dot")


def export(snapshot: Snapshot, fmt: str, level: str) -> str:
    """The graph of a snapshot in a format (`FORMATS`), at the `module` or `component` level."""
    return _RENDERERS[fmt](snapshot, level)


def _rows(snapshot: Snapshot, level: str) -> list[tuple[str, str, str, int, bool]]:
    graph: DependencyGraph = snapshot.graph()
    if level == "component":
        lines = communication_lines(graph, snapshot.component_of)
        return [
            (source, target, "CODE_CALL", weight, False)
            for (source, target), weight in sorted(lines.items())
        ]
    edges = [edge for _, edge in sorted(graph.edges.items())]
    edges += [edge for _, edge in sorted(snapshot.data_model().access.items())]
    return [(edge.source, edge.target, edge.kind, edge.weight, edge.manual) for edge in edges]


def _json(snapshot: Snapshot, level: str) -> str:
    if level == "module":
        data = snapshot.graph().to_dict() | datastores.export(snapshot.data_model())
        data["edges"] += data.pop("data_access")
    else:
        data = {
            "components": sorted(
                {snapshot.component_of(path) for path in snapshot.graph().modules}
            ),
            "lines": [
                {"source": source, "target": target, "references": weight, "weight": weight}
                for source, target, _, weight, _ in _rows(snapshot, level)
            ],
        }
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _csv(snapshot: Snapshot, level: str) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["source", "target", "type", "weight", "manual"])
    for source, target, kind, weight, manual in _rows(snapshot, level):
        writer.writerow([source, target, kind, weight, str(manual).lower()])
    return buffer.getvalue()


def _dot(snapshot: Snapshot, level: str) -> str:
    lines = ['digraph "open-axis" {', "  rankdir=LR;", "  node [shape=box];"]
    for source, target, _, weight, manual in _rows(snapshot, level):
        style = ", style=dashed" if manual else ""
        lines.append(f"  {_quote(source)} -> {_quote(target)} [label={weight}{style}];")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


_RENDERERS: dict[str, Callable[[Snapshot, str], str]] = {"json": _json, "csv": _csv, "dot": _dot}
