# 0036. Read units from the grammar where Lizard misreads ordinary code

- **Status**: Accepted
- **Date**: 2026-12-22

## Context

ADR 0002 chose Lizard for units and tree-sitter for dependencies, and said that where Lizard's unit
boundaries disagree with the spec "we fix it upstream or post-process". Lizard finds units with a
hand-written state machine per language that reads tokens, not syntax. A review found that several
of them go wrong on code that people write every day:

- **Kotlin**: `xs.forEach { x -> log(x) }` erases the function around it and those after it.
  Extension functions are never units. `f: (Int, Int) -> Int` counts as two parameters.
- **C#**: a `<` in a setter makes every later method report 0 parameters; a generic method with a
  `where` clause is missing; accessors, which SPEC §4 calls units, are missing or appear as a unit
  named `if`. `foreach` does not count towards complexity, while `a?.b` and `string? s` do.
- **PHP**: `abstract function area(): float;` swallows the next method. While reproducing this we
  also found that `?int $a` counts as a branch and that `Shape::class` renames the methods after it.
- **Ruby**: a method ends at its first `case`, `x = if` or `until`; an endless method runs to the end
  of its class; a `def` in a heredoc is a unit. `unless` does not count.
- **Python**: a `def` on one line is dropped, and a nested one takes its enclosing function with it.
  A signature whose return type has brackets can lose its whole body.
- **C and C++**: `static_assert(sizeof(int) < 8, "small")` makes later functions report 0 parameters.
- **JavaScript and TypeScript**: every default value counts as a branch.

We already patched Kotlin's state machine (`kotlin_reader`, 120 lines) and counted PHP parameters
from the text (100 lines). Open Axis ships the tree-sitter grammars of C#, Kotlin, PHP, Python and
Ruby for its dependency resolvers.

## Decision

We will choose per language, by how much of Lizard's reading is wrong:

1. **C#, Kotlin, PHP, Python and Ruby take their units from the grammar** (`grammar_units`). A
   language is one tree-sitter query that names its units, their parameter lists, the types that
   qualify their names and the tokens that are decision points; about 15 to 40 lines. One shared pass
   gives every decision point and nested unit to the innermost unit around it. The Kotlin reader and
   the PHP corrections are deleted. PHP's reported defect alone would have been one line, but the two
   others we found show the same state machine failing. Python's would have needed the syntax tree
   to find the lost function anyway. The Kotlin grammar does not know some ordinary Kotlin (below),
   so the reader first replaces those spots by text of the same length on the same lines.
2. **C, C++, JavaScript and TypeScript keep Lizard with one small correction each**
   (`lizard_readers`): brackets of a C parameter list close their own kind, and a default value adds
   nothing.
3. **Java, Go, Swift, Rust, Scala and Dart keep Lizard as it is.** The review found them right.
4. **Lines of code stay Lizard's in every language**, so the definition in SPEC §4 does not move. For
   C#, Kotlin, PHP and Ruby Lizard now only counts lines; its state machines do not run. The one
   correction is the token for a C# verbatim or raw string, which used to run on over the code,
   comments and blank lines after it.
5. **Complexity follows the list in SPEC §8**, which now names the tokens of each grammar-read
   language. An arm counts in every form of switch (`case`, `when`, `in`, C# switch expressions, PHP
   `match`) unless it is the `else`. Where SPEC §8 is silent we kept what Lizard counts: `??` in C#
   but not in PHP, `finally` in Python and `ensure` in Ruby. A default value is not in the list, and
   Python never counted one, so JavaScript and TypeScript no longer do.
6. **Lambdas, closures and blocks belong to the unit around them** in the grammar-read languages, as
   Python's lambdas always did. A PHP closure outside every function stays a unit, as Lizard had it.
   Ruby's `it "..." do` blocks, which Lizard reported as units, are blocks.

## Consequences

- We compared the units of up to 2,500 local files per language before and after. Java (12,596
  units), Swift (8,683), Go (95), Rust (47), Scala and Dart (2 each) did not change by a single
  number. The Go and Rust samples are small, but no code that reads them changed.
- In TypeScript, TSX and JavaScript only complexity changed. In 7,012 of 7,026 files the drop equals
  the number of default values that their grammar finds inside functions; in the two
  others we looked at, one of the two parsers misreads the file.
- In Python 98% of 38,000 units are identical; the rest are one-line functions, restored bodies, and
  corrected names or ends. The functions found are exactly those Python's own `ast` finds, in all
  2,500 files; Lizard missed 429.
- Kotlin gained about 2,750 units and lost about 1,700: lambdas, calls such as `set(index, item)`,
  `private set` and declarations without a body. Repositories in the corrected languages can rate
  lower: a Kotlin game server went from 3.4 to 3.1 overall and a small Android app from 4.5 to 4.4. A
  TypeScript monorepo moved by 0.1 in one sub-characteristic.
- Names of corrected units change (C# accessors and nested types, PHP enums, Ruby setters, Kotlin
  extension functions, some nested Python functions), and with them their fingerprints: triage
  decisions on those findings must be made again.
- **Calibration.** The rating tables (ADR 0012) were calibrated on Lizard's numbers. Nine of the 31
  systems, 36% of the code, are in C#, Kotlin, PHP or Ruby; JavaScript complexity shifts a little too.
  The 4-star limits are published values and do not depend on the benchmark. To bound the effect on
  the others we calibrated without the nine systems: the 3-star points of the three unit properties
  move by at most 0.6 percentage points, and the 2-star points by at most 3.7, except the high and
  very-high columns of unit size (43.3 to 49.0 and 31.0 to 38.1). The 5-star points move by at most
  5.7, always to a looser limit but for one of 0.5. Real corrections will move them less than leaving
  the systems out. We do not recalibrate here; the next benchmark run should measure again.
- Extraction parses these files once more. On 400 files per language it takes 15 to 40% more CPU
  time (Python most), about 1 ms a file at worst; JavaScript and TypeScript take under 10% more. A
  cold `open-axis ratings` took up to half a second longer on Open Axis itself, all Python, and
  the same time within the noise on three other repositories (4 to 15 s).
- The grammars are not perfect either, and an error can cost a file its functions. The Kotlin grammar
  could not read 69 of 2,500 files whole: it does not know a modifier's word as a name (`open("shop")`,
  `val suspend`), a call of `set` after a property, `[]` in an annotation, a guard in a `when` arm, or
  constructor modifiers on their own lines. With those spots rewritten 3 files are left, and of 8,900
  lines that declare a function with a body only 3 give no unit, all inside a string. We have to keep
  that list until the grammar knows them. C# has errors in 7 files, Ruby in 1, PHP (12 files) and
  Python in none.
- `pyproject.toml` now pins Lizard to one exact version, as SPEC §8 already said. It allowed 1.26.2,
  whose C states differ, so a fresh install measured with another extractor than the tests, and
  the corrections here depend on Lizard's internals.
- A grammar upgrade can change measurements. The grammars' versions are now part of the unit cache's
  key, and the fixtures `idiomatic.*` and `soft_keywords.kt`, counted by hand, show what moved.

## Alternatives considered

- **Patch each of Lizard's state machines.** Kotlin's patch was already as long as the whole shared
  reader's logic and still missed lambdas. Every patch also depends on private methods of the pinned
  version.
- **Read every language from its grammar.** One mechanism would be simpler, but it would risk numbers
  that are right today, and no grammar for Swift, Scala, Dart, C or C++ ships with Open Axis.
- **Count lines from the grammar too.** It would save Lizard's pass, but change LOC, volume and
  duplication in small ways everywhere.
- **Fix it upstream first.** Worth doing for the small defects, but releases take time and the
  readers would still guess at syntax.
