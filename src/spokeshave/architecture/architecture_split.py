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

Two families never merge, and no group grows beyond the code breakdown limit. A file left on its
own stays. Nothing is moved: the proposal is advice, read from source text only.
"""

from __future__ import annotations

import heapq
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from itertools import combinations
from posixpath import basename, splitext
from typing import Any

from spokeshave.architecture.architecture import (
    ArchitectureResult,
    Component,
    PathNotFoundError,
    component_at,
)
from spokeshave.core.model import Model
from spokeshave.dependencies.graph import DependencyGraph
from spokeshave.maintainability.components import entanglement
from spokeshave.sources.layout import DIRECTORY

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
    """A proposed subcomponent: its name, its files, and the references among them and between
    them and the rest of the component."""

    name: str
    files: tuple[str, ...]
    internal: int
    external: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "files": list(self.files),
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
    clusters = _merged(split)
    groups = [split.group(files) for files in clusters if len(files) > 1]
    groups.sort(key=lambda group: (-len(group.files), group.name))
    single = [files[0] for files in clusters if len(files) == 1]
    loose = tuple(sorted(inputs.component.files))
    return Proposal(
        inputs.component.path, loose, tuple(groups), tuple(sorted([*split.fixed, *single]))
    )


def check(inputs: Inputs, grouping: Mapping[str, Iterable[str]]) -> tuple[Proposal, list[str]]:
    """A proposal from a grouping that someone else made: each group's name and its files, named
    by path, file name or stem. Loose files that no group names stay; names that match no loose
    file are returned. A file in two groups is an error."""
    loose = tuple(sorted(inputs.component.files))
    split = _Split(inputs, _references(inputs), {}, [], set())
    named, unknown = _resolved(grouping, _lookup(loose))
    groups = [replace(split.group(files), name=name) for name, files in sorted(named.items())]
    groups.sort(key=lambda group: (-len(group.files), group.name))
    taken = {file for files in named.values() for file in files}
    staying = tuple(file for file in loose if file not in taken)
    return Proposal(inputs.component.path, loose, tuple(groups), staying), unknown


def _resolved(
    grouping: Mapping[str, Iterable[str]], lookup: Mapping[str, str]
) -> tuple[dict[str, list[str]], list[str]]:
    """Each group's files, and the names that match no loose file."""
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
    """The references between a proposal's groups, and what component entanglement (SPEC §9.1.6)
    would mark among them: cycles, indirect cycles and transitive lines."""
    group_of = {file: group.name for group in proposal.groups for file in group.files}
    lines: Counter[tuple[str, str]] = Counter()
    for (source, target), count in _references(inputs).items():
        ends = group_of.get(source), group_of.get(target)
        if ends[0] is not None and ends[1] is not None and ends[0] != ends[1]:
            lines[(ends[0], ends[1])] += count
    marked = entanglement(dict(lines))
    return {
        "lines": [{"source": a, "target": b, "weight": n} for (a, b), n in sorted(lines.items())],
        "violations": [
            {"source": v.source, "target": v.target, "kind": v.kind, "weight": v.weight}
            for v in marked.violations
        ],
        "entanglement": marked.degree,
    }


# -- the units of a component and their references ---------------------------------------------


@dataclass
class _Split:
    """The loose files of a component, their references, families and similarities."""

    inputs: Inputs
    references: Counter[tuple[str, str]]  # between units of the component, directed
    families: dict[str, list[str]]
    fixed: list[str]  # markers and shared files: they stay
    front: set[str]  # the files of front-end families
    similarity: dict[tuple[str, str], float] = field(default_factory=dict)

    @classmethod
    def of(cls, inputs: Inputs) -> _Split:
        references = _references(inputs)
        loose = sorted(inputs.component.files)
        families = _families([file for file in loose if stem(file) not in MARKERS])
        users = _users(references)
        front = _front_ends(families, users)
        units = len(loose) + len(inputs.component.children)
        split = cls(inputs, references, families, _fixed(loose, users, families, units), front)
        split.similarity = _similarities(split)
        return split

    def candidates(self) -> list[str]:
        return [file for file in sorted(self.inputs.component.files) if file not in self.fixed]

    def group(self, files: list[str]) -> Group:
        inside = set(files)
        internal = external = 0
        for (source, target), count in sorted(self.references.items()):
            ends = (source in inside) + (target in inside)
            internal += count if ends == BOTH_ENDS else 0
            external += count if ends == 1 else 0
        return Group(_name(self, files), tuple(sorted(files)), internal, external)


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


def _fixed(
    loose: list[str], users: Mapping[str, set[str]], families: Mapping[str, list[str]], units: int
) -> list[str]:
    """Package markers, and shared files: files outside a family that at least 20% of the
    component's units use, and at least three."""
    shared = _shared(users, _members(families), max(SHARED_USERS, SHARED_SHARE * units))
    return [file for file in loose if stem(file) in MARKERS or file in shared]


def _shared(users: Mapping[str, set[str]], in_family: set[str], least: float) -> set[str]:
    return {file for file, using in users.items() if file not in in_family and len(using) >= least}


def _members(families: Mapping[str, list[str]]) -> set[str]:
    return {file for members in families.values() for file in members}


# -- families ----------------------------------------------------------------------------------


def _families(files: list[str]) -> dict[str, list[str]]:
    """Files grouped by name. A file's first-word family holds the files whose names start with
    the same word (at least two); its last-word family, the files with names of two words or more
    that end with the same word, not a number (at least three). Each file joins the larger of its
    families, the last-word one on a tie (a shared ending such as `Exception` names a role); a
    family left with too few files dissolves."""
    named = [file for file in files if words(stem(file))]
    first = _by_word(named, 0, 2)
    last = _by_word([file for file in named if _ends_in_a_word(file)], -1, SUFFIX_FAMILY)
    chosen: dict[tuple[int, str], list[str]] = defaultdict(list)
    for file in named:
        options = [*_option(first, file, 0), *_option(last, file, 1)]
        if options:
            _, kind, word = max(options)
            chosen[(kind, word)].append(file)
    return _named_families(chosen)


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
    family: dict[int, bool]
    sums: dict[tuple[int, int], float]
    limit: int

    def average(self, pair: tuple[int, int]) -> float:
        first, second = pair
        return self.sums[pair] / (len(self.files[first]) * len(self.files[second]))

    def allowed(self, pair: tuple[int, int]) -> bool:
        first, second = pair
        both_families = self.family[first] and self.family[second]
        size = len(self.files[first]) + len(self.files[second])
        return not both_families and size <= self.limit

    def entry(self, pair: tuple[int, int]) -> tuple[float, str, str, int, int]:
        """A heap entry: most similar first, then by the clusters' first files."""
        first, second = pair
        return (-self.average(pair), self.files[first][0], self.files[second][0], first, second)


def _merged(split: _Split) -> list[list[str]]:
    """Average-linkage merging, most similar first, while similarity is at least 0.05."""
    clusters = _start(split)
    heap = [clusters.entry(pair) for pair in sorted(clusters.sums) if clusters.allowed(pair)]
    heapq.heapify(heap)
    while heap and -heap[0][0] >= MIN_SIMILARITY:
        _, _, _, first, second = heapq.heappop(heap)
        if {first, second} <= clusters.files.keys():
            for pair in _merge(clusters, first, second):
                heapq.heappush(heap, clusters.entry(pair))
    return sorted(clusters.files.values())


def _start(split: _Split) -> _Clusters:
    """One cluster per family and per other candidate file, with their similarity sums."""
    files = dict(enumerate(_seeds(split)))
    in_family = _members(split.families)
    family = {index: members[0] in in_family for index, members in files.items()}
    clusters = _Clusters(files, family, {}, split.inputs.limit)
    for first, second in combinations(sorted(files), 2):
        clusters.sums[(first, second)] = _sum(split, files[first], files[second])
    return clusters


def _seeds(split: _Split) -> list[list[str]]:
    seeds = [sorted(members) for _, members in sorted(split.families.items())]
    in_family = _members(split.families)
    return sorted([*seeds, *([file] for file in split.candidates() if file not in in_family)])


def _sum(split: _Split, first: list[str], second: list[str]) -> float:
    return sum(split.similarity[_ordered(a, b)] for a in first for b in second)


def _ordered(first: str, second: str) -> tuple[str, str]:
    return (first, second) if first < second else (second, first)


def _merge(clusters: _Clusters, first: int, second: int) -> Iterable[tuple[int, int]]:
    """Merge two clusters into a new one, and yield its allowed pairs with the others."""
    merged = max(clusters.files) + 1
    clusters.files[merged] = sorted(clusters.files.pop(first) + clusters.files.pop(second))
    clusters.family[merged] = clusters.family[first] or clusters.family[second]
    for other in sorted(clusters.files):
        if other != merged:
            total = _pair_sum(clusters, other, (first, second))
            clusters.sums[(other, merged)] = total
            if clusters.allowed((other, merged)):
                yield (other, merged)


def _pair_sum(clusters: _Clusters, other: int, parts: tuple[int, int]) -> float:
    return sum(clusters.sums.pop((min(other, part), max(other, part)), 0.0) for part in parts)


# -- names -------------------------------------------------------------------------------------


def _name(split: _Split, files: list[str]) -> str:
    """A group's name: its family's, or else the stem of the file the others reference most,
    the module they build on (then the most referenced from anywhere, then the first by path)."""
    for name, members in sorted(split.families.items()):
        if set(members) <= set(files):
            return name
    inside = set(files)
    within: Counter[str] = Counter()
    anywhere: Counter[str] = Counter()
    for (source, target), count in split.references.items():
        anywhere[target] += count
        within[target] += count if source in inside else 0
    return stem(min(files, key=lambda file: (-within[file], -anywhere[file], file)))


# -- the view ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Sources:
    """What a split view reads besides the architecture result: the dependency graph, the text
    of each module and the quality model (for the code breakdown limit and ratings)."""

    graph: DependencyGraph
    texts: Mapping[str, str]
    model: Model


def split_view(
    result: ArchitectureResult,
    sources: Sources,
    path: str | None,
    grouping: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, Any]:
    """The split proposal for a directory component's loose files, by default for the directory
    with the most loose files; or, given a grouping, that grouping checked the same way (SPEC
    §9.2.8, §12.6)."""
    component = _target(result, path)
    limit = int(sources.model.architecture_limits["code_breakdown"][0])
    inputs = Inputs(component, sources.graph, result.chains, sources.texts, limit)
    proposal, unknown = (propose(inputs), []) if grouping is None else check(inputs, grouping)
    rate = sources.model.rate_architecture
    view = {
        "component": proposal.component,
        "loose_files": len(proposal.loose),
        "loose_files_after": len(proposal.staying),
        "code_breakdown": rate("code_breakdown", len(proposal.loose)),
        "code_breakdown_after": rate("code_breakdown", len(proposal.staying)),
        "groups": [group.to_dict() for group in proposal.groups],
        "staying": list(proposal.staying),
        "dependencies": dependencies(inputs, proposal),
    }
    return view | ({"unknown": unknown} if grouping is not None else {})


def _target(result: ArchitectureResult, path: str | None) -> Component:
    if path is None:
        return _most_loose(result)
    component = component_at(result, path)
    if component is None or component.kind != DIRECTORY:
        raise PathNotFoundError(f"{path}: not a directory component")
    return component


def _most_loose(result: ArchitectureResult) -> Component:
    """The directory component with the most loose files (the first by path on a tie)."""
    directories = [item for item in result.components.values() if item.kind == DIRECTORY]
    if not directories:
        raise PathNotFoundError("no directory component to split")
    return min(directories, key=lambda item: (-len(item.files), item.path))
