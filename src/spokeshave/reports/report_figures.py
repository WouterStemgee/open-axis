"""Static SVG figures for the HTML report: a treemap of components and a component graph.

Both are drawn from a snapshot's `structure` (SPEC §9.6.3) without scripts, so the report stays a
single static file. Areas, positions and colours depend only on the snapshot: the same snapshot
gives the same figure.
"""

from __future__ import annotations

import html
import math
from collections.abc import Sequence
from typing import Any

from spokeshave.core.rating import display, stars

WIDTH, HEIGHT = 720, 360
GRAPH_NODES = 24  # the largest components drawn in the graph
_COLOURS = {5: "#1a7f37", 4: "#5aa469", 3: "#d4a72c", 2: "#e8833a", 1: "#cf222e"}
_UNRATED = "#b0b0b0"
Box = tuple[float, float, float, float]  # x, y, width, height


def colour(rating: float | None) -> str:
    return _UNRATED if rating is None else _COLOURS[stars(rating)]


def treemap(components: Sequence[dict[str, Any]]) -> str:
    """Components as rectangles sized by LOC and coloured by maintainability stars."""
    items = [(str(item["name"]), float(item["loc"])) for item in components if item["loc"] > 0]
    ratings = {str(item["name"]): item.get("maintainability") for item in components}
    shapes = []
    for name, (x, y, w, h) in squarify(items, (0.0, 0.0, WIDTH, HEIGHT)):
        title = f"{name}: {int(dict(items)[name])} LOC, maintainability {_shown(ratings[name])}"
        label = (
            f'<text x="{x + 4:.1f}" y="{y + 14:.1f}">{html.escape(_short(name, w))}</text>'
            if w > 48 and h > 18  # noqa: PLR2004 - room for a label
            else ""
        )
        shapes.append(
            f'<g><title>{html.escape(title)}</title><rect x="{x:.1f}" y="{y:.1f}" '
            f'width="{w:.1f}" height="{h:.1f}" fill="{colour(ratings[name])}" stroke="#fff"/>'
            f"{label}</g>"
        )
    description = f"Treemap of {len(items)} components by LOC, coloured by maintainability"
    return _svg(description, "".join(shapes))


def squarify(items: Sequence[tuple[str, float]], box: Box) -> list[tuple[str, Box]]:
    """A squarified treemap: rectangles with areas proportional to the values, largest first."""
    total = sum(value for _, value in items)
    if total <= 0:
        return []
    scale = box[2] * box[3] / total
    pending = [(name, value * scale) for name, value in sorted(items, key=lambda i: (-i[1], i[0]))]
    placed: list[tuple[str, Box]] = []
    row: list[tuple[str, float]] = []
    while pending:
        side = min(box[2], box[3])
        if side <= 1e-9:  # noqa: PLR2004 - rounding left no room: the rest is too small to draw
            break
        if not row or _worst([*row, pending[0]], side) <= _worst(row, side):
            row.append(pending.pop(0))
            continue
        box = _place(row, box, placed)
        row = []
    if row and min(box[2], box[3]) > 1e-9:  # noqa: PLR2004
        _place(row, box, placed)
    return placed


def _worst(row: Sequence[tuple[str, float]], side: float) -> float:
    total = sum(area for _, area in row)
    return max(
        max(side * side * area / total**2, total**2 / (side * side * area)) for _, area in row
    )


def _place(row: Sequence[tuple[str, float]], box: Box, placed: list[tuple[str, Box]]) -> Box:
    """Lay a row along the box's shorter side; return the box that is left."""
    x, y, w, h = box
    total = sum(area for _, area in row)
    if w >= h:
        width, top = total / h, y
        for name, area in row:
            placed.append((name, (x, top, width, area / width)))
            top += area / width
        return (x + width, y, w - width, h)
    height, left = total / w, x
    for name, area in row:
        placed.append((name, (left, y, area / height, height)))
        left += area / height
    return (x, y + height, w, h - height)


def graph(components: Sequence[dict[str, Any]], lines: Sequence[dict[str, Any]]) -> str:
    """The largest components on a circle, with an arrow per dependency line, thicker for more
    references."""
    chosen = sorted(components, key=lambda item: (-item["loc"], item["name"]))[:GRAPH_NODES]
    names = sorted(str(item["name"]) for item in chosen)
    ratings = {str(item["name"]): item.get("maintainability") for item in chosen}
    at = _circle(names)
    shown = [line for line in lines if line["source"] in at and line["target"] in at]
    heaviest = max((int(line["weight"]) for line in shown), default=1)
    edges = "".join(_edge(line, at, heaviest) for line in shown)
    nodes = "".join(_node(name, at[name], ratings[name]) for name in names)
    description = f"Dependencies between {len(names)} components: {len(shown)} lines"
    marker = (
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="9" '
        'markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#57606a"/></marker></defs>'
    )
    return _svg(description, marker + edges + nodes)


def _circle(names: Sequence[str]) -> dict[str, tuple[float, float]]:
    """Positions on an ellipse that fills the figure, leaving room for labels at the sides."""
    across, down = WIDTH / 2 - LABEL_ROOM, HEIGHT / 2 - 24
    return {
        name: (
            WIDTH / 2 + across * math.cos(2 * math.pi * index / len(names) - math.pi / 2),
            HEIGHT / 2 + down * math.sin(2 * math.pi * index / len(names) - math.pi / 2),
        )
        for index, name in enumerate(names)
    }


LABEL_ROOM = 170  # pixels kept free at each side for node labels


NODE_RADIUS = 9.0


def _edge(line: dict[str, Any], at: dict[str, tuple[float, float]], heaviest: int) -> str:
    (x1, y1), (x2, y2) = at[line["source"]], at[line["target"]]
    length = math.hypot(x2 - x1, y2 - y1) or 1.0
    dx, dy = (x2 - x1) / length * NODE_RADIUS, (y2 - y1) / length * NODE_RADIUS
    width = 1 + 3 * int(line["weight"]) / heaviest
    title = f"{line['source']} → {line['target']}: {line['weight']} references"
    return (
        f'<g><title>{html.escape(title)}</title><line x1="{x1 + dx:.1f}" y1="{y1 + dy:.1f}" '
        f'x2="{x2 - dx:.1f}" y2="{y2 - dy:.1f}" stroke="#57606a" stroke-opacity="0.6" '
        f'stroke-width="{width:.1f}" marker-end="url(#arrow)"/></g>'
    )


def _node(name: str, position: tuple[float, float], rating: float | None) -> str:
    x, y = position
    anchor = "start" if x >= WIDTH / 2 else "end"
    offset = NODE_RADIUS + 3 if anchor == "start" else -(NODE_RADIUS + 3)
    return (
        f"<g><title>{html.escape(f'{name}: maintainability {_shown(rating)}')}</title>"
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{NODE_RADIUS}" fill="{colour(rating)}"/>'
        f'<text x="{x + offset:.1f}" y="{y + 4:.1f}" text-anchor="{anchor}">'
        f"{html.escape(name)}</text></g>"
    )


def _short(name: str, width: float) -> str:
    room = max(int(width / 7), 1)  # about seven pixels a character
    return name if len(name) <= room else name[: max(room - 1, 1)] + "…"


def _shown(rating: float | None) -> str:
    return "not measured" if rating is None else display(rating)


def _svg(description: str, content: str) -> str:
    return (
        f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" height="{HEIGHT}" role="img" '
        f'aria-label="{html.escape(description)}" font-family="sans-serif" font-size="12">'
        f"{content}</svg>"
    )
