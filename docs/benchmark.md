# The open benchmark

Open Axis's star ratings come from rating tables: for each property, the values that earn 5, 4,
3 and 2 stars. The 4-star limits are published in public maintainability guidance; the other points
are not. The open benchmark calibrates them in the open ([ADR 0006](adr/0006-open-quality-model.md),
[SPEC §9.6.5](SPEC.md#965-calibration-and-the-open-benchmark)): a list of open-source repositories
at pinned commits, the measurement of each, and the script that turns the measurements into a
model. Anyone can rerun it, check the numbers and propose changes.

Open Axis's ratings do not equal, approximate or certify any commercial rating. The method is
the published one, but the measurement details differ, and so does the benchmark.

## What is measured

Each repository is measured with Open Axis's default configuration, whatever configuration the
repository has, so every system is measured the same way: production code only (tests,
generated and vendored code are left out by the usual scope rules), one source root at the
repository root, top-level components one directory deep. On top of that, each repository's
`exclude` list in `repositories.toml` leaves out what the default scope would keep but is not
production code: examples, documentation, benchmarks, build tooling and test support. A result file in
[`benchmark/results/<model>/`](../benchmark/results/) holds the production LOC per language, the cumulative
risk profiles of unit size, unit complexity, unit interfacing and module coupling, and the
duplication, exposed share (100% minus component independence) and component entanglement.

## The repositories

31 repositories in 10 languages, 429,397 lines of production code (measured with Open Axis
0.15.0.dev0), chosen for a permissive licence, wide use, active maintenance, mostly production code,
and a spread of sizes
([`benchmark/repositories.toml`](../benchmark/repositories.toml)):

| Repository | Language | Commit | Production LOC |
|---|---|---|---|
| [requests](https://github.com/psf/requests) | python | `76dfda3dbbe3` | 3,594 |
| [flask](https://github.com/pallets/flask) | python | `49943b5a9441` | 4,215 |
| [click](https://github.com/pallets/click) | python | `656c391b60c9` | 6,767 |
| [rich](https://github.com/Textualize/rich) | python | `3a109ccdffe5` | 19,673 |
| [httpx](https://github.com/encode/httpx) | python | `e347fb5e93b9` | 5,773 |
| [jsoup](https://github.com/jhy/jsoup) | java | `d90d57521d93` | 20,032 |
| [commons-lang](https://github.com/apache/commons-lang) | java | `671042bb21d8` | 34,008 |
| [spring-petclinic](https://github.com/spring-projects/spring-petclinic) | java | `1a87d2987d2c` | 932 |
| [gson](https://github.com/google/gson) | java | `b222bd63834f` | 13,052 |
| [okhttp](https://github.com/square/okhttp) | kotlin | `86886b585655` | 30,887 |
| [moshi](https://github.com/square/moshi) | kotlin | `fda59acd68a0` | 9,003 |
| [gin](https://github.com/gin-gonic/gin) | go | `eb4d4b52e5a0` | 5,364 |
| [cobra](https://github.com/spf13/cobra) | go | `27be41434d81` | 5,165 |
| [chi](https://github.com/go-chi/chi) | go | `7a71d40988a6` | 2,993 |
| [fzf](https://github.com/junegunn/fzf) | go | `6307f4dd36e7` | 23,081 |
| [zod](https://github.com/colinhacks/zod) | typescript | `d8df72cf5f73` | 32,107 |
| [ky](https://github.com/sindresorhus/ky) | typescript | `1feef4d0774c` | 2,432 |
| [zustand](https://github.com/pmndrs/zustand) | typescript | `e76346b36c1e` | 1,697 |
| [express](https://github.com/expressjs/express) | javascript | `43fca52d28a4` | 1,141 |
| [axios](https://github.com/axios/axios) | javascript | `26fd9fd43a0c` | 8,656 |
| [jquery](https://github.com/jquery/jquery) | javascript | `1bb74a971d61` | 7,203 |
| [newtonsoft-json](https://github.com/JamesNK/Newtonsoft.Json) | csharp | `52fa3aef1f2c` | 45,345 |
| [polly](https://github.com/App-vNext/Polly) | csharp | `c1ef2cfe0399` | 16,865 |
| [automapper](https://github.com/AutoMapper/AutoMapper) | csharp | `6fb123e23569` | 8,050 |
| [ripgrep](https://github.com/BurntSushi/ripgrep) | rust | `3e85c6c148fd` | 35,734 |
| [serde](https://github.com/serde-rs/serde) | rust | `0233d4172335` | 19,163 |
| [clap](https://github.com/clap-rs/clap) | rust | `275db34ea9ac` | 24,821 |
| [guzzle](https://github.com/guzzle/guzzle) | php | `99d8c546272f` | 13,407 |
| [symfony-console](https://github.com/symfony/console) | php | `47783db7f9ae` | 15,741 |
| [sinatra](https://github.com/sinatra/sinatra) | ruby | `2e3f79139154` | 4,466 |
| [jekyll](https://github.com/jekyll/jekyll) | ruby | `97c3bdc822df` | 8,030 |

## How the model is derived

For every column, the 5-, 3- and 2-star maxima are the 5th, 65th and 95th percentiles of the
systems: the points a 5/30/30/30/5 distribution of stars would use. The 4-star maximum stays the
published limit, so the benchmark's own systems are not spread 5/30/30/30/5. Every band keeps a width of its own, so that a small difference in
a value never costs a whole star: the 5-star point lies between a quarter and three quarters of the
4-star limit, the 3-star point is at least 1.25 times the 4-star limit, and the 2-star point at
least 1.25 times the 3-star point. Component independence and entanglement are calibrated from
the 13 systems whose top-level components depend on each other; with one component, independence
is trivially complete.

The systems were measured twice, at the same commits:

| Model | Measured with | |
|---|---|---|
| `open-axis-2026.1` | 0.8.0.dev0 | the default until 0.15.0 ([ADR 0012](adr/0012-first-calibrated-model.md)) |
| `open-axis-2026.2` | 0.15.0.dev0 | the default, measured after the corrections of 0.14.0 to units and dependencies; rates module coupling stricter ([ADR 0041](adr/0041-recalibrated-model.md) compares the two) |

Set `model.name = "open-axis-2026.1"` to keep the ratings of 0.8.0 to 0.14.0 comparable. The
uncalibrated `open-axis-2026` stays available in the same way.

## Reproducing it

```bash
uv run python scripts/benchmark.py fetch --cache ~/.cache/open-axis-benchmark
uv run python scripts/benchmark.py measure --cache ~/.cache/open-axis-benchmark --name open-axis-2026.2
uv run python scripts/calibrate.py --base open-axis-2026 --name open-axis-2026.2
uv run python scripts/compare_models.py --cache ~/.cache/open-axis-benchmark \
    --old open-axis-2026.1 --new open-axis-2026.2
```

`fetch` needs network access once: it makes shallow clones at the pinned commits, without
submodules, LFS files or hooks. Nothing in a repository is ever run. Measuring the same commits
with the same Open Axis version gives byte-identical result files, and the model file depends
on nothing but those results and the base model. Fetching takes about 220 MB of disk, and measuring
about a minute on a laptop. A later version of Open Axis can measure differently: to reproduce a
model's results, use the version its file names. (`scripts/benchmark.py` of 0.8.0 takes no `--name` and
writes to `benchmark/results/` itself.)

## Limits

- 31 systems is a small benchmark, and only 13 calibrate the component values. A percentile
  between ranks is interpolated, so one system can move a point; adding systems is the most useful
  contribution.
- Every system counts once, whatever its size, and its profile is pooled over its languages,
  while ratings average per language.
- Open-source libraries and frameworks are not a random sample of all software.
- The architecture scales (component coupling, cohesion and the others) are not calibrated yet;
  they keep the published 4-star limits and the derived points.
- Measurement changes in Open Axis (a resolver that finds more dependencies, a unit rule) change
  the results; a model names the Open Axis version its results were measured with, and a
  recalibration is an ADR.

## The split benchmark

Split proposals ([SPEC §9.2.8](SPEC.md#928-split-proposals)) group a directory's loose files into
new subdirectories. [`benchmark/split.toml`](../benchmark/split.toml) checks them against what
people made ([ADR 0015](adr/0015-split-benchmark.md)):

- nine packages of the open benchmark whose authors split them into subdirectories. Every module
  below the package is treated as loose, and the proposal is compared with the real subdirectories;
- Open Axis's own flat package at commit `f83cd1a` (`f16fc80` before the history was rewritten),
  compared with three groupings made by hand before anyone saw a proposal
  ([`benchmark/split/`](../benchmark/split/)).

The score is pairwise F1: of the pairs of files the proposal puts together, how many people put
together too, and the other way round. `uv run python scripts/split_benchmark.py --cache DIR`
writes [`benchmark/split/results.json`](../benchmark/split/results.json) after `fetch`. It also
counts, over all cases, the cycles between the proposal's groups and its groups without a
reference inside.

| | Open Axis vs hand | People vs each other | Mean over all cases | Cycles | Groups without references |
|---|---|---|---|---|---|
| ADR 0014 (first version) | 0.49 | 0.77 | 0.21 | | |
| ADR 0015 | 0.49 | 0.77 | 0.44 | 24 | 12 |
| ADR 0026 | 0.42 | 0.77 | 0.43 | 3 | 2 |

Proposals are well below people on Open Axis's own package: people group by what each module is
for, which references and words only partly show. Since ADR 0026 proposals add no cycles between
their groups, which the hand groupings have (7 to 14 each), so they cannot agree with those there. Treat a proposal as a first draft, and check the
grouping you make with `--check`.

## Proposing a change

Add or replace repositories in `benchmark/repositories.toml` (leave `commit` empty and run
`scripts/benchmark.py pin` to pin the current head), then fetch, measure and calibrate, and open a
pull request with the new results and an ADR for the recalibration.
