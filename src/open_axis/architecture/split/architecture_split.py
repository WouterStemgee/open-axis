"""Split proposals: how to group a component's loose files into subcomponents (SPEC §9.2.8).

Code breakdown counts a component's loose files, the files directly in it. This module proposes
subcomponents for them the way a person would group them (ADR 0014):

1. Package markers stay, and so do **shared** files, which much of the component uses.
2. Files whose names share their first word form a **family**, as do three or more whose names end
   with the same word; a file joins the larger of its two families.
3. The remaining files and families are merged, most similar first. Similarity combines the
   references between two files, discounted for files that reference or are referenced by many,
   the neighbours they share, and the words their text uses. Direct references from **front
   ends** (families that only package markers and other front ends use, such as a command line)
   are left out: an entry point uses everything, which says nothing about where those files
   belong.

Two families never merge, no merge puts groups (the component's existing subdirectories included)
on a new cycle, and no group grows beyond the code breakdown limit. A group whose files never
reference each other dissolves, unless a role or the user makes it. A file left on its own stays.
Nothing is moved: the proposal is advice, read from source text only.
"""

from __future__ import annotations

import heapq
import itertools
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from itertools import combinations
from posixpath import basename, splitext
from typing import Any

from open_axis.architecture.architecture import (
    Component,
)
from open_axis.architecture.split.split_roles import RoleGroup, Roles, role_groups, spelled
from open_axis.core.rating import PERCENT
from open_axis.dependencies.graph import DependencyGraph
from open_axis.maintainability.components import Violation, cycles_of, entanglement
from open_axis.roles.classify import is_catalogue
from open_axis.roles.mixed import Separation

MARKERS = frozenset(
    {"__init__", "__main__", "index", "main", "mod", "lib", "doc", "package-info", "module-info"}
)
SHARED_SHARE = 0.2  # used by at least this share of the component's units: a shared file
SHARED_USERS = 3  # and by at least this many
STRUCTURE_WEIGHT = 0.6  # the weight of direct references in a similarity
NEIGHBOUR_WEIGHT = 0.15  # the weight of shared neighbours; words weigh the rest
MIN_SIMILARITY = 0.035  # groups less similar than this stay apart
SUFFIX_FAMILY = 3  # names ending in the same word form a family from this many files
MIN_WORD = 3  # shorter words carry no meaning of their own
MIN_BASE = 4  # a plural ending is removed only where this many letters remain
BOTH_ENDS = 2
TOP = "top"  # in a grouping or a seed: the files that stay
PLAIN, ANCHORED, CLOSED = 0, 1, 2  # clusters: a file; a family or seed; a role group
MERGED = "+"  # the key of a merged cluster while a merge is weighed
# A last word that says how a file serves its part, not what the part is: `OverviewParts`.
GENERIC_WORDS = frozenset(
    {"part", "parts", "util", "utils", "helper", "helpers", "common", "shared"}
)
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Identifiers that carry no topic: keywords, built-in types and common words.
_STOP_WORDS = """
abc and annotations any are args assert async await bool break but byte bytes can case catch
char class cls const continue dataclass def default del dict does elif else enum except export
extends false field final finally float for from func function global has have impl implements
import int interface its kwargs lambda len let list long mapping none nonlocal not null object
one only optional override package pass print private protected public raise return self
sequence set should static str string struct super switch that the then this throw throws true
try tuple type typing use val value var void when where which while with yield
"""
_STOP = frozenset(_STOP_WORDS.split())


@dataclass(frozen=True)
class Group:
    """A proposed subcomponent: its name, its files, the references among them and between them
    and the rest of the component, the directory they go to, and whether that exists already."""

    name: str
    files: tuple[str, ...]
    internal: int
    external: int
    path: str = ""
    existing: bool = False
    linked: int = 0  # its files that reference another of them, or that one references

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "existing": self.existing,
            "files": list(self.files),
            "linked_files": self.linked,
            "internal_references": self.internal,
            "external_references": self.external,
        }


@dataclass(frozen=True)
class Proposal:
    """The groups proposed for a component's loose files, and the files that stay."""

    component: str
    loose: tuple[str, ...]
    groups: tuple[Group, ...]
    staying: tuple[str, ...]


@dataclass(frozen=True)
class Inputs:
    """What a proposal reads: the component, the dependency graph, the components containing each
    module, the text of each loose file, and the most files a group may hold."""

    component: Component
    graph: DependencyGraph
    chains: Mapping[str, list[str]]
    texts: Mapping[str, str]
    limit: int = 10
    # Groups the user seeded, by name, with their files; `top` lists files that stay.
    seeds: Mapping[str, list[str]] = field(default_factory=dict)
    folders: Mapping[str, int] = field(default_factory=dict)  # directory names in the repository
    separation: Separation | None = None  # how its file roles come apart, when it mixes them


def words(name: str) -> list[str]:
    """The words of a name, lower case: split at `_`, `-`, `.`, spaces and changes of case."""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    return [part.lower() for part in re.split(r"[\s_.\-]+", spaced) if part]


def stem(path: str) -> str:
    return splitext(basename(path))[0]


def propose(inputs: Inputs) -> Proposal:
    """The proposal for the loose files of one component."""
    split = _Split.of(inputs)
    clusters = _cohering(split, _merged(split))
    names = _names(split, [files for files in clusters if split.is_group(files)])
    groups = _largest_first([split.group(files, name) for name, files in names.items()])
    single = [files[0] for files in clusters if not split.is_group(files)]
    loose = tuple(sorted(inputs.component.files))
    return Proposal(
        inputs.component.path, loose, tuple(groups), tuple(sorted([*split.fixed, *single]))
    )


def check(inputs: Inputs, grouping: Mapping[str, Iterable[str]]) -> tuple[Proposal, list[str]]:
    """A proposal from a grouping that someone else made: each group's name and its files, named
    by path, file name or stem. Loose files that no group names stay; names that match no loose
    file are returned. A file in two groups is an error."""
    loose = sorted(inputs.component.files)
    split = _Split(inputs, _references(inputs), {}, [], set())
    named, unknown = _resolved(_without_top(grouping), loose)
    groups = [split.group(files, name) for name, files in sorted(named.items())]
    staying = tuple(_without(loose, _members(named)))
    proposal = Proposal(inputs.component.path, tuple(loose), _largest_first(groups), staying)
    return proposal, unknown


def _without_top(grouping: Mapping[str, Iterable[str]]) -> dict[str, Iterable[str]]:
    return {name: files for name, files in grouping.items() if name != TOP}


def _largest_first(groups: list[Group]) -> tuple[Group, ...]:
    return tuple(sorted(groups, key=lambda group: (-len(group.files), group.name)))


def _without(files: Iterable[str], leaving: set[str]) -> list[str]:
    return [file for file in files if file not in leaving]


def seeded(inputs: Inputs, grouping: Mapping[str, Iterable[str]]) -> tuple[Proposal, list[str]]:
    """The proposal seeded with a grouping someone made, and the names in it that match no loose
    file."""
    seeds, unknown = _resolved(grouping, inputs.component.files)
    return propose(replace(inputs, seeds=seeds)), unknown


def _resolved(
    grouping: Mapping[str, Iterable[str]], loose: Iterable[str]
) -> tuple[dict[str, list[str]], list[str]]:
    """Each group's files, named by path, file name or stem, and the names that match no loose
    file. A file in two groups is an error."""
    lookup = _lookup(loose)
    named: dict[str, list[str]] = {}
    seen: set[str] = set()
    unknown: list[str] = []
    for name, entries in sorted(grouping.items()):
        found = [lookup[entry] for entry in entries if entry in lookup]
        unknown += [entry for entry in entries if entry not in lookup]
        if seen & set(found):
            raise ValueError(f"{sorted(seen & set(found))[0]} is in two groups")
        seen |= set(found)
        named[name] = found
    return {name: files for name, files in named.items() if files}, sorted(unknown)


def _lookup(loose: Iterable[str]) -> dict[str, str]:
    """Each loose file by its path, its file name and its stem."""
    found: dict[str, str] = {}
    for file in loose:
        for key in (file, basename(file), stem(file)):
            found.setdefault(key, file)
    return found


def dependencies(inputs: Inputs, proposal: Proposal) -> dict[str, Any]:
    """The references between a proposal's groups, and between them and the component's existing
    subdirectories (named by path), with what component entanglement (SPEC §9.1.6) would mark
    among them: cycles, indirect cycles and transitive lines. What only the existing
    subdirectories do to each other is left out."""
    groups = {group.name for group in proposal.groups}
    every = _between(_references(inputs), _places(inputs, proposal))
    rings = [ring for ring in cycles_of(every) if ring & groups]
    marked = [item for item in entanglement(every).violations if _involves(item, groups, rings)]
    shown = {line: number for line, number in sorted(every.items()) if set(line) & groups}
    total = sum(shown.values())
    return {
        "lines": [_line(line, number) for line, number in shown.items()],
        "violations": [
            {**_line((item.source, item.target), item.weight), "kind": item.kind} for item in marked
        ],
        "entanglement": PERCENT * sum(item.weight for item in marked) / total if total else None,
        "cycle_free": not rings,
    }


def _places(inputs: Inputs, proposal: Proposal) -> dict[str, str]:
    """The group of each file that has one, and each existing subdirectory: its path, or the
    group that goes into it."""
    joined = {group.path: group.name for group in proposal.groups}
    placed = {file: group.name for group in proposal.groups for file in group.files}
    return placed | {child: joined.get(child, child) for child in inputs.component.children}


def _between(
    references: Mapping[tuple[str, str], int], placed: Mapping[str, str]
) -> dict[tuple[str, str], int]:
    """The references from place to place."""
    lines: Counter[tuple[str, str]] = Counter()
    for (source, target), number in references.items():
        if source in placed and target in placed and placed[source] != placed[target]:
            lines[(placed[source], placed[target])] += number
    return dict(lines)


def _involves(item: Violation, groups: set[str], rings: list[set[str]]) -> bool:
    """Whether a marked line is of the proposal: one of its ends is a group, or it is on a cycle
    with one."""
    ends = {item.source, item.target}
    return bool(ends & groups) or any(ends <= ring for ring in rings)


def _line(line: tuple[str, str], count: int) -> dict[str, Any]:
    return {"source": line[0], "target": line[1], "references": count, "weight": count}


# -- the units of a component and their references ---------------------------------------------


@dataclass
class _Split:
    """The loose files of a component, their references, families and similarities."""

    inputs: Inputs
    references: Counter[tuple[str, str]]  # between units of the component, directed
    families: dict[str, list[str]]  # families by name, and the groups the user seeded
    fixed: list[str]  # markers, shared files and files the user keeps at the top: they stay
    front: set[str]  # the files of front-end families
    roles: list[RoleGroup] = field(default_factory=list)  # nothing joins a role group
    seeded: set[str] = field(default_factory=set)  # files in a group the user seeded
    similarity: dict[tuple[str, str], float] = field(default_factory=dict)

    @classmethod
    def of(cls, inputs: Inputs) -> _Split:
        usage = _Usage.of(inputs)
        placed = _Placed.of(inputs, usage)
        families = _families(placed.free, usage.references)
        front = _front_ends(families, usage.users)
        fixed = placed.fixed(usage, families)
        split = cls(inputs, usage.references, families | placed.seeds, fixed, front)
        split.roles, split.seeded = placed.roles, _members(placed.seeds)
        split.similarity = _similarities(split)
        return split

    @property
    def closed(self) -> dict[str, list[str]]:
        """The files of each role group, by its name."""
        return {group.name: group.files for group in self.roles}

    def candidates(self) -> list[str]:
        return [file for file in sorted(self.inputs.component.files) if file not in self.fixed]

    def linked(self, files: Iterable[str]) -> set[str]:
        """The files that reference another of these files or that one references."""
        among = set(files)
        return {file for pair in self.references if set(pair) <= among for file in pair}

    def touches(self, first: list[str], second: list[str]) -> bool:
        """Whether a file of one cluster references a file of the other."""
        one, other = set(first), set(second)
        return any({a, b} & one and {a, b} & other for a, b in self.references)

    def may_merge(self, clusters: _Clusters, pair: tuple[int, int]) -> bool:
        """Whether two clusters may merge: never into a new cycle between groups, and in a
        directory with role groups, only views that reference each other (a part's views render
        each other)."""
        if self.roles and not self.touches(*(clusters.files[key] for key in pair)):
            return False
        return not self.adds_cycle(clusters.files, pair)

    def adds_cycle(self, clusters: Mapping[int, list[str]], pair: tuple[int, int]) -> bool:
        """Whether merging two clusters would put two groups on a cycle that were on none together
        before: through the merged group, which stands for both clusters it merges."""
        keyed = {str(key): files for key, files in clusters.items()}
        parts = {str(pair[0]), str(pair[1])}
        before = _Cycles.of(self.cycles(keyed))
        ring = _ring(self.cycles(_merged_into(keyed, parts)))
        return not before.joined(ring, parts)

    def cycles(self, clusters: Mapping[str, list[str]]) -> list[set[str]]:
        """The sets of groups on a cycle together, with the component's subdirectories; a cluster
        of one file is no group and stays."""
        owner = {key: files for key, files in clusters.items() if self.is_group(files)}
        owner |= {child: [child] for child in self.inputs.component.children}
        return cycles_of(_between(self.references, _owners(owner)))

    def is_seed(self, files: list[str]) -> bool:
        return bool(files) and files[0] in self.seeded

    def is_group(self, files: list[str]) -> bool:
        """Whether a cluster is a group: two files or more, or a group the user seeded."""
        return len(files) > 1 or self.is_seed(files)

    def group(self, files: list[str], name: str) -> Group:
        """A group of files under a name: a role group goes where its role goes, and one named
        like an existing subdirectory, whatever its case, goes into that."""
        inside = set(files)
        internal = external = 0
        for (source, target), count in sorted(self.references.items()):
            ends = (source in inside) + (target in inside)
            internal += count if ends == BOTH_ENDS else 0
            external += count if ends == 1 else 0
        path, existing = self._place(name)
        linked = len(self.linked(files))
        shown = basename(path) if existing and not self._is_role(name) else name
        return Group(shown, tuple(sorted(files)), internal, external, path, existing, linked)

    def _is_role(self, name: str) -> bool:
        return any(group.name == name for group in self.roles)

    def _place(self, name: str) -> tuple[str, bool]:
        """The directory of a group, and whether the component has it already."""
        component = self.inputs.component
        inside = name if component.path == "." else f"{component.path}/{name}"
        path = next((group.path for group in self.roles if group.name == name), inside)
        known = {child.casefold(): child for child in sorted(component.children)}
        found = known.get(path.casefold())
        return (path, False) if found is None else (found, True)


def _references(inputs: Inputs) -> Counter[tuple[str, str]]:
    """References between the units of the component: each loose file, and each child with the
    modules below it."""
    unit_of = _units(inputs.component.path, inputs.chains)
    counts: Counter[tuple[str, str]] = Counter()
    for edge in inputs.graph.graph_edges():
        source, target = unit_of.get(edge.source), unit_of.get(edge.target)
        if source is not None and target is not None and source != target:
            counts[(source, target)] += edge.weight
    return counts


def _units(path: str, chains: Mapping[str, list[str]]) -> dict[str, str]:
    """The unit of each module in the component: a loose file is its own; a module below a
    child belongs to the child."""
    units: dict[str, str] = {}
    for module, chain in chains.items():
        if path in chain:
            below = chain[chain.index(path) + 1 :]
            units[module] = below[0] if below else module
    return units


def _users(references: Counter[tuple[str, str]]) -> dict[str, set[str]]:
    users: dict[str, set[str]] = defaultdict(set)
    for source, target in references:
        users[target].add(source)
    return users


@dataclass(frozen=True)
class _Usage:
    """The references between the component's units, the units that use each, and from how many
    users a file is shared: 20% of the units, and at least three."""

    references: Counter[tuple[str, str]]
    users: Mapping[str, set[str]]
    shared_from: float

    @classmethod
    def of(cls, inputs: Inputs) -> _Usage:
        references = _references(inputs)
        units = len(inputs.component.files) + len(inputs.component.children)
        return cls(references, _users(references), max(SHARED_USERS, SHARED_SHARE * units))

    def shared(self, apart: set[str]) -> set[str]:
        """The shared files, but for those set apart."""
        using = self.users.items()
        return {
            file for file, users in using if file not in apart and len(users) >= self.shared_from
        }


@dataclass(frozen=True)
class _Placed:
    """Loose files placed before any clustering: the groups the user seeded, the files they keep
    at the top, package markers, role groups, and the free files left for families and merging."""

    seeds: dict[str, list[str]]
    staying: list[str]  # files the user keeps at the top, package markers and catalogues
    roles: list[RoleGroup]
    free: list[str]

    @classmethod
    def of(cls, inputs: Inputs, usage: _Usage) -> _Placed:
        seeds = {name: sorted(files) for name, files in _without_top(inputs.seeds).items()}
        top = list(inputs.seeds.get(TOP, ()))
        loose = _without(sorted(inputs.component.files), _members(seeds) | set(top))
        marks = [file for file in loose if stem(file) in MARKERS or is_catalogue(file)]
        rest = _without(loose, set(marks))
        roles = role_groups(Roles(rest, usage.references, usage.shared(set())), inputs.separation)
        free = _without(rest, {file for group in roles for file in group.files})
        seeds, roles = _seeded_roles(seeds, roles)
        return cls(seeds, sorted([*top, *marks]), roles, free)

    def fixed(self, usage: _Usage, families: Mapping[str, list[str]]) -> list[str]:
        """Files that stay: those placed at the top, and shared free files outside a family. In
        a directory with role groups, shared files have a role group to go to."""
        shared = set() if self.roles else usage.shared(_members(families))
        return sorted([*self.staying, *(file for file in self.free if file in shared)])


def _seeded_roles(
    seeds: dict[str, list[str]], roles: list[RoleGroup]
) -> tuple[dict[str, list[str]], list[RoleGroup]]:
    """A role group the user seeded under its name joins that seed."""
    joined = {group.name: group.files for group in roles if group.name in seeds}
    grown = {name: sorted([*files, *joined.get(name, [])]) for name, files in seeds.items()}
    return grown, [group for group in roles if group.name not in seeds]


def _members(families: Mapping[str, list[str]]) -> set[str]:
    return {file for members in families.values() for file in members}


# -- families ----------------------------------------------------------------------------------


def _families(files: list[str], references: Counter[tuple[str, str]]) -> dict[str, list[str]]:
    """Files grouped by name. A file's first-word family holds the files whose names start with
    the same word (at least two); its last-word family, the files with names of two words or more
    that end with the same word, not a number (at least three). Each file joins the larger of its
    families, the last-word one on a tie (a shared ending such as `Exception` names a role); a
    family left with too few files dissolves."""
    named = [file for file in files if words(stem(file))]
    first = _by_word(named, 0, 2)
    last = _by_word([file for file in named if _ends_in_a_word(file)], -1, SUFFIX_FAMILY)
    return _named_families(_cohesive(_chosen(named, (first, last)), references))


def _chosen(
    files: list[str], by: tuple[Mapping[str, list[str]], Mapping[str, list[str]]]
) -> dict[tuple[int, str], list[str]]:
    """Each file in the larger of its first-word and last-word families, the last on a tie."""
    chosen: dict[tuple[int, str], list[str]] = defaultdict(list)
    for file in files:
        options = [*_option(by[0], file, 0), *_option(by[1], file, 1)]
        if options:
            _, kind, word = max(options)
            chosen[(kind, word)].append(file)
    return chosen


def _cohesive(
    chosen: Mapping[tuple[int, str], list[str]], references: Iterable[tuple[str, str]]
) -> dict[tuple[int, str], list[str]]:
    """The families with two files that reference each other: a name alone makes no group."""
    linked = {frozenset(pair) for pair in references}
    return {key: members for key, members in chosen.items() if _linked(members, linked)}


def _linked(members: list[str], linked: set[frozenset[str]]) -> bool:
    """Whether two of the files reference each other."""
    return any(frozenset(pair) in linked for pair in combinations(members, 2))


def _ends_in_a_word(file: str) -> bool:
    """Whether a file's name has two words or more and its last is no number."""
    name = words(stem(file))
    return len(name) > 1 and not name[-1].isdigit()


def _option(by: Mapping[str, list[str]], file: str, kind: int) -> list[tuple[int, int, str]]:
    """The family a file has among `by`, as (size, kind, word): kind 0 for a first-word family,
    1 for a last-word family."""
    return [(len(members), kind, word) for word, members in by.items() if file in members]


def _named_families(chosen: Mapping[tuple[int, str], list[str]]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for (kind, word), members in sorted(chosen.items()):
        if len(members) >= (SUFFIX_FAMILY if kind else 2):
            found.setdefault(word if kind else _common_name(members), members)
    return found


def _by_word(files: list[str], position: int, minimum: int) -> dict[str, list[str]]:
    """Files by one word of their names, a plural `s` ignored, where at least `minimum` share it."""
    by: dict[str, list[str]] = defaultdict(list)
    for file in files:
        by[words(stem(file))[position].removesuffix("s")].append(file)
    return {word: members for word, members in by.items() if len(members) >= minimum}


def _common_name(files: list[str]) -> str:
    """The words the files' names start with, as written in the shortest name."""
    names = sorted((words(stem(file)) for file in files), key=lambda name: (len(name), name))
    shared = names[0]
    for other in names[1:]:
        count = 0
        while count < min(len(shared), len(other)) and _same(shared[count], other[count]):
            count += 1
        shared = shared[:count]
    return "_".join(shared)


def _same(first: str, second: str) -> bool:
    return first.removesuffix("s") == second.removesuffix("s")


def _front_ends(families: Mapping[str, list[str]], users: Mapping[str, set[str]]) -> set[str]:
    """The files of front-end families: families that only package markers and other front ends
    use."""
    family_of = {file: name for name, members in families.items() for file in members}
    found: set[str] = set()
    while added := _newly_front(families, users, (family_of, found)):
        found |= added
    return _members({name: families[name] for name in found})


def _newly_front(
    families: Mapping[str, list[str]],
    users: Mapping[str, set[str]],
    front: tuple[dict[str, str], set[str]],
) -> set[str]:
    family_of, found = front
    return {
        name
        for name, members in families.items()
        if name not in found and _only_front(members, users, (family_of, found | {name}))
    }


def _only_front(
    members: list[str], users: Mapping[str, set[str]], front: tuple[dict[str, str], set[str]]
) -> bool:
    family_of, names = front
    return all(
        stem(user) in MARKERS or family_of.get(user) in names
        for member in members
        for user in users.get(member, ())
    )


# -- similarity --------------------------------------------------------------------------------


def _similarities(split: _Split) -> dict[tuple[str, str], float]:
    """Similarity of every pair of candidate files: references, discounted for files with many
    (each reference count divided by the geometric mean of both files' totals), and words."""
    candidates = split.candidates()
    links = _links(split, set(candidates))
    totals: Counter[str] = Counter()
    for (first, second), count in links.items():
        totals[first] += count
        totals[second] += count
    vectors = _vectors({file: split.inputs.texts.get(file, "") for file in candidates})
    neighbours = _neighbours(split.references)
    result: dict[tuple[str, str], float] = {}
    for first, second in combinations(candidates, 2):
        count = links.get((first, second), 0)
        structure = count / math.sqrt(totals[first] * totals[second]) if count else 0.0
        shared = _cosine(neighbours.get(first, {}), neighbours.get(second, {}))
        text = _cosine(vectors[first], vectors[second])
        result[(first, second)] = _weighed(structure, shared, text)
    return result


def _weighed(structure: float, shared: float, text: float) -> float:
    words_weight = 1 - STRUCTURE_WEIGHT - NEIGHBOUR_WEIGHT
    return STRUCTURE_WEIGHT * structure + NEIGHBOUR_WEIGHT * shared + words_weight * text


def _neighbours(references: Counter[tuple[str, str]]) -> dict[str, dict[str, float]]:
    """Each unit's neighbours, the units it references or is referenced by, front ends included:
    two files that one command or one module both use are related. A neighbour weighs the less,
    the more units it neighbours; vectors are normalised to length 1."""
    linked: dict[str, set[str]] = defaultdict(set)
    for source, target in references:
        linked[source].add(target)
        linked[target].add(source)
    rarity = {unit: math.log(len(linked) / len(others)) for unit, others in linked.items()}
    return {unit: _normalised(others, rarity) for unit, others in sorted(linked.items())}


def _normalised(units: set[str], weights: Mapping[str, float]) -> dict[str, float]:
    vector = {unit: weights[unit] for unit in sorted(units) if weights[unit]}
    length = math.sqrt(sum(weight * weight for weight in vector.values())) or 1.0
    return {unit: weight / length for unit, weight in vector.items()}


def _links(split: _Split, candidates: set[str]) -> Counter[tuple[str, str]]:
    """References between candidates in both directions, without those of front ends."""
    front = split.front
    links: Counter[tuple[str, str]] = Counter()
    for (source, target), count in split.references.items():
        ends = {source, target}
        if ends <= candidates and not ends & front:
            first, second = sorted(ends)
            links[(first, second)] += count
    return links


def _vectors(texts: Mapping[str, str]) -> dict[str, dict[str, float]]:
    """TF-IDF vectors of the words in each text, normalised to length 1. Words that every text
    uses are left out."""
    bags = {file: _bag(text) for file, text in texts.items()}
    rarity = _rarity(bags)
    return {file: _unit_vector(bag, rarity) for file, bag in bags.items()}


def _rarity(bags: Mapping[str, Counter[str]]) -> dict[str, float]:
    """The inverse document frequency of each word: 0 for a word every text uses."""
    documents = Counter(word for bag in bags.values() for word in bag)
    return {word: math.log(len(bags) / count) for word, count in sorted(documents.items())}


def _unit_vector(bag: Counter[str], rarity: Mapping[str, float]) -> dict[str, float]:
    weights = {
        word: (1 + math.log(count)) * rarity[word]
        for word, count in sorted(bag.items())
        if rarity[word]
    }
    length = math.sqrt(sum(weight * weight for weight in weights.values())) or 1.0
    return {word: weight / length for word, weight in weights.items()}


def _bag(text: str) -> Counter[str]:
    """The words of a text's identifiers and comments, in base form, without stop words."""
    bag: Counter[str] = Counter()
    for identifier in _IDENTIFIER.findall(text):
        bag.update(_base(word) for word in words(identifier) if _meaningful(word))
    return bag


def _meaningful(word: str) -> bool:
    return len(word) >= MIN_WORD and not word.isdigit() and word not in _STOP


def _base(word: str) -> str:
    """A word without its plural ending, where at least four letters remain."""
    for ending, replacement in (("ies", "y"), ("es", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= MIN_BASE:
            return word[: -len(ending)] + replacement
    return word


def _cosine(first: Mapping[str, float], second: Mapping[str, float]) -> float:
    return sum(weight * second.get(word, 0.0) for word, weight in first.items())


# -- merging -----------------------------------------------------------------------------------


@dataclass
class _Clusters:
    """Clusters by id, with the sum of the similarities between the files of each pair."""

    files: dict[int, list[str]]
    kind: dict[int, int]  # PLAIN, ANCHORED (a family or a seed) or CLOSED (a role group)
    sums: dict[tuple[int, int], float]
    limit: int

    def average(self, pair: tuple[int, int]) -> float:
        first, second = pair
        return self.sums[pair] / (len(self.files[first]) * len(self.files[second]))

    def allowed(self, pair: tuple[int, int]) -> bool:
        kinds = sorted((self.kind[pair[0]], self.kind[pair[1]]))
        size = len(self.files[pair[0]]) + len(self.files[pair[1]])
        return kinds[1] != CLOSED and kinds != [ANCHORED, ANCHORED] and size <= self.limit

    def entry(self, pair: tuple[int, int]) -> tuple[float, str, str, int, int]:
        """A heap entry: most similar first, then by the clusters' first files."""
        first, second = pair
        return (-self.average(pair), self.files[first][0], self.files[second][0], first, second)


def _merged(split: _Split) -> list[list[str]]:
    """Average-linkage merging, most similar first, while similarity is at least 0.035, never
    into a new cycle between groups."""
    clusters = _start(split)
    heap = [clusters.entry(pair) for pair in sorted(clusters.sums) if clusters.allowed(pair)]
    heapq.heapify(heap)
    while heap and -heap[0][0] >= MIN_SIMILARITY:
        _, _, _, first, second = heapq.heappop(heap)
        live = {first, second} <= clusters.files.keys()
        if live and split.may_merge(clusters, (first, second)):
            for pair in _merge(clusters, first, second):
                heapq.heappush(heap, clusters.entry(pair))
    return sorted(clusters.files.values())


def _cohering(split: _Split, clusters: list[list[str]]) -> list[list[str]]:
    """The clusters, without those that only wording holds together: their files stay."""
    given = [set(files) for files in split.closed.values()]
    kept: list[list[str]] = []
    for files in clusters:
        holds = split.is_seed(files) or set(files) in given or split.linked(files)
        kept += [files] if holds else [[file] for file in files]
    return sorted(kept)


def _start(split: _Split) -> _Clusters:
    """One cluster per family, seed and role group, and per other candidate file, with their
    similarity sums."""
    seeds = _seeds(split)
    files = {index: members for index, (members, _) in enumerate(seeds)}
    kind = {index: kind for index, (_, kind) in enumerate(seeds)}
    clusters = _Clusters(files, kind, {}, split.inputs.limit)
    for first, second in combinations(sorted(files), 2):
        clusters.sums[(first, second)] = _sum(split, files[first], files[second])
    return clusters


def _seeds(split: _Split) -> list[tuple[list[str], int]]:
    """The first clusters and their kinds: families and seeds, role groups, and single files."""
    anchored = [(sorted(members), ANCHORED) for members in split.families.values()]
    closed = [(sorted(members), CLOSED) for members in split.closed.values()]
    placed = _members(split.families) | _members(split.closed)
    return sorted([*anchored, *closed, *_singles(split, placed)])


def _singles(split: _Split, placed: set[str]) -> list[tuple[list[str], int]]:
    """The candidate files in no family, seed or role group, each a cluster; one that references
    no loose file and that none references never merges and stays."""
    linked = split.linked(split.inputs.component.files)
    single = _without(split.candidates(), placed)
    return [([file], PLAIN if file in linked else CLOSED) for file in single]


# -- cycles between groups ----------------------------------------------------------------------


@dataclass(frozen=True)
class _Cycles:
    """For each group on a cycle with other groups, the number of that cycle."""

    index: dict[str, int]

    @classmethod
    def of(cls, cycles: list[set[str]]) -> _Cycles:
        return cls({key: number for number, keys in enumerate(cycles) for key in keys})

    def joined(self, ring: set[str], merged: set[str]) -> bool:
        """Whether every two groups on a ring were on a cycle together before; the merged group
        stands for the clusters it merges."""
        parts = [merged if key == MERGED else {key} for key in sorted(ring)]
        return all(self.together(first, second) for first, second in combinations(parts, 2))

    def together(self, first: set[str], second: set[str]) -> bool:
        """Whether a cluster of the first set was on a cycle with a cluster of the second."""
        index = self.index
        return any(a in index and index[a] == index.get(b) for a in first for b in second)


def _merged_into(clusters: Mapping[str, list[str]], parts: set[str]) -> dict[str, list[str]]:
    """The clusters with these merged into one, under the key MERGED."""
    after = {key: files for key, files in clusters.items() if key not in parts}
    after[MERGED] = [file for key in sorted(parts) for file in clusters[key]]
    return after


def _ring(cycles: list[set[str]]) -> set[str]:
    """The groups on a cycle with the merged group; empty if it is on none."""
    return next((keys for keys in cycles if MERGED in keys), set())


def _owners(groups: Mapping[str, list[str]]) -> dict[str, str]:
    """The group of each file in one."""
    return {file: key for key, files in groups.items() for file in files}


def _sum(split: _Split, first: list[str], second: list[str]) -> float:
    return sum(split.similarity[_ordered(a, b)] for a in first for b in second)


def _ordered(first: str, second: str) -> tuple[str, str]:
    return (first, second) if first < second else (second, first)


def _merge(clusters: _Clusters, first: int, second: int) -> Iterable[tuple[int, int]]:
    """Merge two clusters into a new one, and yield its allowed pairs with the others."""
    merged = max(clusters.files) + 1
    clusters.files[merged] = sorted(clusters.files.pop(first) + clusters.files.pop(second))
    clusters.kind[merged] = max(clusters.kind[first], clusters.kind[second])
    for other in sorted(clusters.files):
        if other != merged:
            total = _pair_sum(clusters, other, (first, second))
            clusters.sums[(other, merged)] = total
            if clusters.allowed((other, merged)):
                yield (other, merged)


def _pair_sum(clusters: _Clusters, other: int, parts: tuple[int, int]) -> float:
    return sum(clusters.sums.pop((min(other, part), max(other, part)), 0.0) for part in parts)


# -- names -------------------------------------------------------------------------------------


def _names(split: _Split, clusters: list[list[str]]) -> dict[str, list[str]]:
    """The groups by name, each name once whatever its case: many file systems see `Steps` and
    `steps` as one directory. Seeds and role groups take their names first."""
    seeds = {name: files for name, files in split.families.items() if split.is_seed(files)}
    given = split.closed | seeds
    named = {name: files for files in clusters if (name := _covering(given, files))}
    for files in clusters:
        if not _covering(given, files):
            named[_free_name(split, files, {name.casefold() for name in named})] = files
    return named


def _free_name(split: _Split, files: list[str], taken: set[str]) -> str:
    """A group's name that is not taken: its family's, or else the stem of a file, the one the
    others reference most first; written as the repository writes a directory."""
    family = _covering(split.families, files)
    options = [family] * bool(family) + _built_on(split, files)
    written = [spelled(option, split.inputs.folders) for option in options]
    return next(name for name in _distinct(written) if name.casefold() not in taken)


def _distinct(names: list[str]) -> Iterator[str]:
    """The names, then the first of them with a number, for when all are taken."""
    yield from names
    yield from (f"{names[0]}_{number}" for number in itertools.count(2))


def _covering(named: Mapping[str, list[str]], files: list[str]) -> str:
    """The first name whose files are all among these files; empty if none."""
    inside = set(files)
    return next((name for name, members in sorted(named.items()) if set(members) <= inside), "")


def _built_on(split: _Split, files: list[str]) -> list[str]:
    """The stems of the files, the module the others build on first: the one they reference most
    (then the most referenced from anywhere, then the first by path), without a generic last
    word."""
    inside = set(files)
    within: Counter[str] = Counter()
    anywhere: Counter[str] = Counter()
    for (source, target), references in split.references.items():
        anywhere[target] += references
        within[target] += references if source in inside else 0
    ranked = sorted(files, key=lambda file: (-within[file], -anywhere[file], file))
    return [_specific(stem(file)) for file in ranked]


def _specific(name: str) -> str:
    """A name without a generic last word: `OverviewParts` names the part `overview`."""
    parts = words(name)
    return "_".join(parts[:-1]) if len(parts) > 1 and parts[-1] in GENERIC_WORDS else name
