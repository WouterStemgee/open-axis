---
name: explore-architecture
description: >
  Explores the structure of the repository with Open Axis's dependency graph: the components,
  what depends on what, the dependencies across a file's or directory's boundary, cycles and rule
  violations, and the weakest directories. Read-only. Use for "how is this codebase organised",
  "what depends on this module", "what would this change affect", "where does this code belong".
---

# Explore architecture

Answer structural questions from the dependency graph, then confirm in the code. Never change
files. In Claude Code, hand the question to the `open-axis:architecture-explorer` agent when it is
available; it follows these same steps in its own context.

Use the MCP tools when they are available (`architecture_get_internal`,
`architecture_get_external_deps`, `architecture_get_worst_dirs`, `architecture_get_findings`,
`architecture_get_split_proposal`, `architecture_get_layer_proposal`); otherwise use the command
line:

| Question | Command |
|---|---|
| What are the components and how do they depend on each other? | `open-axis architecture internal [directory]` |
| What depends on this file or directory, or what does it use? | `open-axis architecture deps <path> --direction incoming\|outgoing` |
| Where is the structure weakest? | `open-axis architecture worst --count 10` |
| Which dependencies break a rule, form a cycle or depend on a less stable component? | `open-axis architecture findings [--path <path>]` |
| Which way should the dependencies go? | `open-axis architecture propose-layers [path] [--depth 2]` |
| A picture of the components | `open-axis architecture graph --level component --format dot` |
| How should a directory with too many loose files be split? | `open-axis architecture split [directory]` |
| Does my grouping of those files create cycles? | `open-axis architecture split <directory> --check grouping.toml` |
| Split it, but keep these groups | `open-axis architecture split <directory> --seed groups.toml` |

## Steps

1. Start from the top-level components, then narrow down to the directories the question is about.
2. For impact questions, list the incoming dependencies of what would change, with counts.
3. Read the files the graph points at before you explain how they work; cite paths and lines.
4. The graph leaves out references it cannot resolve to exactly one module. A missing dependency
   means "not measured", not "independent": mention it when the answer depends on it.
5. A split proposal is a first draft: it agrees with groupings made by hand about two-thirds as
   well as people agree with each other. Read each proposed group's files (their docstrings or
   header comments say what they are for), move a file to the group whose purpose it serves, and
   name each group after its purpose. Then check your grouping with `open-axis architecture split
   <directory> --check grouping.toml` (MCP: `grouping`) and fix the cycles it reports between
   groups before anyone moves files. When the user already knows some groups, seed the proposal
   with them (`--seed`, MCP: `seed`) instead of regrouping by hand. Say which files you placed
   differently from the proposal and why. A proposal whose `cycle_free` is false has families
   that depend on each other: say so first. For "where does this new file belong", use the group of the files it will reference and
   resemble most.

Report the answer first, then the evidence, in a few lines.
