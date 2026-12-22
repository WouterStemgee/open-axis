# 0035. Python annotations that never run are type-only references

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

[ADR 0024](0024-runtime-references-in-module-coupling.md) made module coupling count the statements
that couple at run time: a TypeScript statement that only names a type is an edge line, but adds no
fan-in. It noted that Python annotations under `if TYPE_CHECKING:` are erased too and were not
marked yet.

Python has two cases that are certain from one file's text. A name that only an
`if TYPE_CHECKING:` block imports does not exist at run time, so nothing that runs can use it. In a
module with `from __future__ import annotations`, no annotation is evaluated when the module runs.
Typed code bases use both throughout, so modules that define shared data classes collected fan-in
from every signature that mentions them. In Open Axis itself, 1119 of the 2624 statements that refer
to another module are such annotations.

## Decision

1. A use of a name whose every import in the file is under `if TYPE_CHECKING:` (or
   `typing.TYPE_CHECKING`) is type-only.
2. In a file with `from __future__ import annotations`, a use inside an annotation of a parameter,
   a return value or a variable is type-only.
3. Everything ADR 0024 decides about type-only references holds: they stay in the graph with their
   weight, so cycles, entanglement, independence and drift still see them; `type_only_weight`
   counts them; fan-in leaves them out; a line that also has a runtime use counts.

Annotations in other files are evaluated, so they count. String annotations stay unresolved.

## Consequences

- Python fan-in drops where annotations are postponed. On this repository (same commit, same
  model), with the other resolver fixes of the same change: total fan-in 2539 → 1505, very high
  risk module coupling 10.6% → 3.9% of the code, its rating 2.5 → 2.8. No edge disappears.
- Libraries that read annotations at run time (Pydantic, FastAPI, `typing.get_type_hints`) do use
  those types. Their annotations are type-only here too in a file with the `__future__` import:
  which classes a library inspects is not certain from the text, and the graph under-reports
  rather than over-reports.
- Files without either construct are unchanged, also on Python 3.14, which evaluates annotations
  only on demand: the source does not say which version runs it.
- `tests/fixtures/coupling/python` holds the expected numbers.

## Alternatives considered

- **Mark every annotation**: without the `__future__` import, annotations of functions and classes
  are evaluated when the module is imported, and renaming the class breaks that import.
- **Mark a name only when all its uses in the file are annotations**: a statement would then count
  or not depending on other statements of the file; ADR 0024 judges each statement.
