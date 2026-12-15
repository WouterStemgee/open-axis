"""Build the CWE-to-category data files of the security and reliability models (SPEC §9.3.2).

The mappings come from views that MITRE publishes in the CWE catalog. A weakness that a view does
not list takes the category of its nearest listed ancestor, so specific CWEs that scanners report
still get one. Ancestors are found through the view's own ChildOf relations when it has them (ISO
5055, view 1305), else through the Research Concepts view (1000): primary parents first, other
parents only when the primary line finds nothing. When several ancestors at the same distance are
listed, the one with the lowest CWE number decides, so an inherited CWE has one category.

The OWASP ASVS 4.0 model takes its categories from the ASVS chapters and its CWEs from the
requirements of ASVS 4.0.3's machine-readable release; the standard is licensed CC BY-SA 4.0, and
so is that model's file (NOTICE).

Usage (needs network access once, to download the catalog and ASVS):

    python scripts/build_security_models.py --download
    python scripts/build_security_models.py --catalog path/to/cwec_v5.0.xml --asvs path/to/asvs.json

It also writes the Research Concepts view's ChildOf relations to
`src/open_axis/data/cwe-research-parents.json`, along which team models (`security.model_file`)
inherit at run time; both use `open_axis.security.cwe_ancestry`.

The output in `src/open_axis/data/` is committed; Open Axis never downloads it at run time.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from open_axis.security.cwe_ancestry import Ancestry

CATALOG_URL = "https://cwe.mitre.org/data/xml/cwec_latest.xml.zip"
OUTPUT = Path(__file__).resolve().parent.parent / "src" / "open_axis" / "data" / "security_models"
RESEARCH_VIEW = "1000"

# model name -> (view ID, how categories are formed)
#   "groupings": each grouping member of the view is a category ("A01:2021 - ...")
#   "grouping:<id>": the weaknesses of one grouping, each weakness its own category
#   "members": the weaknesses of the view, each weakness its own category (ranked lists)
MODELS = {
    "owasp-top10-2021": ("1344", "groupings"),
    "owasp-top10-2025": ("1450", "groupings"),
    "cwe-top25": ("1435", "members"),
    "iso-5055-security": ("1305", "grouping:1308"),
    "iso-5055-reliability": ("1305", "grouping:1306"),
    "reliability-top10": ("", "curated"),
    "owasp-asvs-4": ("", "asvs"),
}
# OWASP ASVS 4.0.3, machine-readable release: each requirement lists its CWEs. The standard is
# licensed CC BY-SA 4.0, and so is the model built from it (NOTICE).
ASVS_URL = (
    "https://raw.githubusercontent.com/OWASP/ASVS/v4.0.3/4.0/docs_en/"
    "OWASP%20Application%20Security%20Verification%20Standard%204.0.3-en.json"
)
ASVS_LICENSE = "CC-BY-SA-4.0"
# Open Axis's own reliability model (SPEC §9.4): its categories and the CWEs placed in them.
# Inter-process communication has no CWE assigned yet.
RELIABILITY_TOP10 = {
    "inter-process-communication": ("Inter-process communication", ()),
    "logic-and-data-flow": ("Logic and data flow", (480, 481, 482, 483, 484, 570, 571, 665, 670)),
    "memory-allocation-and-release": (
        "Memory allocation and release",
        (401, 415, 416, 590, 762, 789),
    ),
    "concurrency-and-synchronization": (
        "Concurrency and synchronization",
        (362, 366, 367, 543, 567, 662, 667, 820, 821, 833),
    ),
    "pointers": ("Pointers", (476, 690, 824, 825)),
    "resource-management": ("Resource management", (400, 404, 459, 664, 772, 775)),
    "hard-coded-configuration": ("Hard-coded configuration", (547, 1051, 1052)),
    "error-handling": ("Error handling", (248, 390, 391, 392, 396, 397, 703, 754, 755)),
    "arithmetic": ("Arithmetic", (190, 191, 369, 681, 682)),
    "dead-irrelevant-and-obsolete-code": (
        "Dead, irrelevant and obsolete code",
        (477, 561, 563, 1164),
    ),
}
_CATEGORY = re.compile(r"Category (?P<id>A\d\d:\d{4}) - (?P<title>.+)$")


def load_catalog(arguments: argparse.Namespace) -> ET.Element:
    if arguments.catalog:
        return ET.parse(arguments.catalog).getroot()  # noqa: S314 - MITRE's published catalog
    with urllib.request.urlopen(CATALOG_URL, timeout=120) as response:
        archive = zipfile.ZipFile(io.BytesIO(response.read()))
    name = next(item for item in archive.namelist() if item.endswith(".xml"))
    return ET.fromstring(archive.read(name))  # noqa: S314 - MITRE's published catalog


class Catalog:
    def __init__(self, root: ET.Element) -> None:
        self.ns = root.tag.split("}")[0] + "}"
        self.version = root.get("Version", "")
        self.date = root.get("Date", "")
        self.views = {item.get("ID"): item for item in root.iter(self.ns + "View")}
        self.groupings = {item.get("ID"): item for item in root.iter(self.ns + "Grouping")}
        self.weaknesses = {item.get("ID"): item for item in root.iter(self.ns + "Weakness")}
        # view -> weakness -> [(parent, primary)]
        self.parents: dict[str, dict[str, list[tuple[str, bool]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for weakness_id, weakness in self.weaknesses.items():
            for relation in weakness.iter(self.ns + "Related_Weakness"):
                if relation.get("Nature") == "ChildOf":
                    view = str(relation.get("View_ID"))
                    primary = relation.get("Ordinal") == "Primary"
                    entry = (str(relation.get("CWE_ID")), primary)
                    self.parents[view][str(weakness_id)].append(entry)

    def members(self, element: ET.Element, view: str) -> list[str]:
        return [
            str(member.get("CWE_ID"))
            for member in element.iter(self.ns + "Has_Member")
            if member.get("View_ID") == view
        ]

    def name(self, cwe: str) -> str:
        item = self.weaknesses.get(cwe)
        if item is None:
            item = self.groupings.get(cwe)
        return item.get("Name", "") if item is not None else ""


def build(catalog: Catalog, model: str, asvs: dict[str, Any] | None = None) -> dict[str, object]:
    view, how = MODELS[model]
    if how == "asvs":
        return _asvs_model(catalog, model, asvs or {})
    if how == "curated":
        categories, direct = _curated()
    elif how == "groupings":
        categories, direct = _from_groupings(catalog, view)
    else:
        categories, direct = _from_weaknesses(catalog, view, how)
    mapping = {cwe: sorted(found) for cwe, found in direct.items()}
    for cwe in catalog.weaknesses:
        if cwe not in mapping and (inherited := _inherited(catalog, str(cwe), direct, view)):
            mapping[str(cwe)] = sorted(inherited)
    return {
        "model": model,
        "source": (
            f"MITRE CWE {catalog.version} ({catalog.date}), view {view}"
            if view
            else f"Open Axis's own, on MITRE CWE {catalog.version} ({catalog.date})"
        ),
        "categories": dict(sorted(categories.items())),
        "cwe": dict(sorted(mapping.items(), key=lambda item: int(item[0]))),
    }


Built = tuple[dict[str, str], dict[str, set[str]]]


def _asvs_model(catalog: Catalog, model: str, asvs: dict[str, Any]) -> dict[str, object]:
    """ASVS chapters as categories, from the CWEs each requirement lists; a CWE no requirement
    lists takes the chapters of its nearest listed ancestor in the Research Concepts view."""
    categories: dict[str, str] = {}
    direct: dict[str, set[str]] = defaultdict(set)
    for chapter in asvs["Requirements"]:
        categories[chapter["Shortcode"]] = chapter["Name"]
        for section in chapter["Items"]:
            for requirement in section["Items"]:
                for cwe in requirement.get("CWE") or []:
                    direct[str(cwe)].add(chapter["Shortcode"])
    chapters = {code: int(code[1:]) for code in categories}  # V1 .. V14, in that order
    mapping = {cwe: sorted(found, key=chapters.__getitem__) for cwe, found in direct.items()}
    for cwe in catalog.weaknesses:
        if cwe not in mapping and (inherited := _inherited(catalog, str(cwe), direct, "")):
            mapping[str(cwe)] = sorted(inherited, key=chapters.__getitem__)
    return {
        "model": model,
        "source": (
            f"OWASP ASVS {asvs['Version']} (CC BY-SA 4.0), requirement CWEs; inherited along "
            f"MITRE CWE {catalog.version} ({catalog.date})"
        ),
        "license": ASVS_LICENSE,
        "categories": dict(sorted(categories.items(), key=lambda item: int(item[0][1:]))),
        "cwe": dict(sorted(mapping.items(), key=lambda item: int(item[0]))),
    }


def _curated() -> Built:
    categories: dict[str, str] = {}
    direct: dict[str, set[str]] = defaultdict(set)
    for category, (title, cwes) in RELIABILITY_TOP10.items():
        categories[category] = title
        for cwe in cwes:
            direct[str(cwe)].add(category)
    return categories, direct


def _from_groupings(catalog: Catalog, view: str) -> Built:
    """Each grouping of the view is a category (`A01:2021 - Broken Access Control`)."""
    categories: dict[str, str] = {}
    direct: dict[str, set[str]] = defaultdict(set)
    for grouping_id in catalog.members(catalog.views[view], view):
        match = _CATEGORY.search(catalog.name(grouping_id))
        if match is not None:
            categories[match["id"]] = match["title"]
            for cwe in catalog.members(catalog.groupings[grouping_id], view):
                direct[cwe].add(match["id"])
    return categories, direct


def _from_weaknesses(catalog: Catalog, view: str, how: str) -> Built:
    """Each weakness of the view (or of one grouping) is its own category."""
    categories: dict[str, str] = {}
    direct: dict[str, set[str]] = defaultdict(set)
    source = catalog.views[view]
    if how.startswith("grouping:"):
        source = catalog.groupings[how.split(":", 1)[1]]
    for rank, cwe in enumerate(catalog.members(source, view), start=1):
        label = f"CWE-{cwe}"
        categories[label] = (f"#{rank} " if how == "members" else "") + catalog.name(cwe)
        direct[cwe].add(label)
    return categories, direct


def _inherited(catalog: Catalog, cwe: str, direct: dict[str, set[str]], view: str) -> set[str]:
    """The categories of the nearest ancestor that the view lists (`cwe_ancestry`)."""
    own = [view] if view and view != RESEARCH_VIEW and view in catalog.parents else []
    hierarchies = [catalog.parents[hierarchy] for hierarchy in [*own, RESEARCH_VIEW]]
    return Ancestry(direct, hierarchies).inherited(cwe)


def research_parents(catalog: Catalog) -> dict[str, object]:
    """The Research Concepts view's ChildOf relations, for team models loaded at run time."""
    parents = catalog.parents[RESEARCH_VIEW]
    return {
        "source": f"MITRE CWE {catalog.version} ({catalog.date}), view {RESEARCH_VIEW}: ChildOf",
        "parents": {
            cwe: [[parent, primary] for parent, primary in sorted(links, key=_link_order)]
            for cwe, links in sorted(parents.items(), key=lambda item: int(item[0]))
        },
    }


def _link_order(link: tuple[str, bool]) -> tuple[bool, int]:
    return (not link[1], int(link[0]))


def _load_asvs(path: Path | None) -> dict[str, Any]:
    if path is not None:
        loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return loaded
    with urllib.request.urlopen(ASVS_URL, timeout=120) as response:
        downloaded: dict[str, Any] = json.loads(response.read())
        return downloaded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--download", action="store_true", help=f"download {CATALOG_URL}")
    source.add_argument("--catalog", type=Path, help="a downloaded cwec_*.xml file")
    parser.add_argument("--asvs", type=Path, help=f"a downloaded ASVS 4.0.3 JSON ({ASVS_URL})")
    arguments = parser.parse_args()
    catalog = Catalog(load_catalog(arguments))
    asvs = _load_asvs(arguments.asvs)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for model in MODELS:
        data = build(catalog, model, asvs)
        target = OUTPUT / f"{model}.json"
        target.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{target.name}: {len(data['categories'])} categories, {len(data['cwe'])} CWEs")
    hierarchy = research_parents(catalog)
    target = OUTPUT.parent / "cwe-research-parents.json"
    target.write_text(json.dumps(hierarchy, indent=1) + "\n", encoding="utf-8")
    print(f"{target.name}: {len(hierarchy['parents'])} CWEs with parents")  # type: ignore[arg-type]
    return 0


if __name__ == "__main__":
    sys.exit(main())
