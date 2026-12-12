# The open benchmark

Spokeshave's star ratings come from rating tables: for each property, the values that earn 5, 4,
3 and 2 stars. The 4-star limits are published in public maintainability guidance; the other points
are not. The open benchmark calibrates them in the open ([ADR 0006](adr/0006-open-quality-model.md),
[SPEC §9.6.5](SPEC.md#965-calibration-and-the-open-benchmark)): a list of open-source repositories
at pinned commits, the measurement of each, and the script that turns the measurements into a
model. Anyone can rerun it, check the numbers and propose changes.

Spokeshave's ratings do not equal, approximate or certify any commercial rating. The method is
the published one, but the measurement details differ, and so does the benchmark.

## What is measured

Each repository is measured with Spokeshave's default configuration, whatever configuration the
repository has, so every system is measured the same way: production code only (tests,
generated and vendored code are left out by the usual scope rules), one source root at the
repository root, top-level components one directory deep. A result file in
[`benchmark/results/`](../benchmark/results/) holds the production LOC per language, the cumulative
risk profiles of unit size, unit complexity, unit interfacing and module coupling, and the
duplication, exposed share (100% minus component independence) and component entanglement.

## The repositories

31 repositories in 10 languages, 488,011 lines of production code, chosen for a permissive licence,
wide use, active maintenance, mostly production code, and a spread of sizes
([`benchmark/repositories.toml`](../benchmark/repositories.toml)):

| Repository | Language | Commit | Production LOC |
|---|---|---|---|
| [requests](https://github.com/psf/requests) | python | `76dfda3dbbe3` | 3,738 |
| [flask](https://github.com/pallets/flask) | python | `49943b5a9441` | 4,601 |
| [click](https://github.com/pallets/click) | python | `656c391b60c9` | 7,561 |
| [rich](https://github.com/Textualize/rich) | python | `3a109ccdffe5` | 32,897 |
| [httpx](https://github.com/encode/httpx) | python | `e347fb5e93b9` | 5,773 |
| [jsoup](https://github.com/jhy/jsoup) | java | `d90d57521d93` | 20,032 |
| [commons-lang](https://github.com/apache/commons-lang) | java | `671042bb21d8` | 34,008 |
| [spring-petclinic](https://github.com/spring-projects/spring-petclinic) | java | `1a87d2987d2c` | 932 |
| [gson](https://github.com/google/gson) | java | `b222bd63834f` | 13,704 |
| [okhttp](https://github.com/square/okhttp) | kotlin | `86886b585655` | 44,017 |
| [moshi](https://github.com/square/moshi) | kotlin | `fda59acd68a0` | 10,508 |
| [gin](https://github.com/gin-gonic/gin) | go | `eb4d4b52e5a0` | 5,364 |
| [cobra](https://github.com/spf13/cobra) | go | `27be41434d81` | 5,165 |
| [chi](https://github.com/go-chi/chi) | go | `7a71d40988a6` | 3,859 |
| [fzf](https://github.com/junegunn/fzf) | go | `6307f4dd36e7` | 23,081 |
| [zod](https://github.com/colinhacks/zod) | typescript | `d8df72cf5f73` | 42,493 |
| [ky](https://github.com/sindresorhus/ky) | typescript | `1feef4d0774c` | 2,806 |
| [zustand](https://github.com/pmndrs/zustand) | typescript | `e76346b36c1e` | 2,326 |
| [express](https://github.com/expressjs/express) | javascript | `43fca52d28a4` | 2,369 |
| [axios](https://github.com/axios/axios) | javascript | `26fd9fd43a0c` | 9,975 |
| [jquery](https://github.com/jquery/jquery) | javascript | `1bb74a971d61` | 7,203 |
| [newtonsoft-json](https://github.com/JamesNK/Newtonsoft.Json) | csharp | `52fa3aef1f2c` | 45,450 |
| [polly](https://github.com/App-vNext/Polly) | csharp | `c1ef2cfe0399` | 21,917 |
| [automapper](https://github.com/AutoMapper/AutoMapper) | csharp | `6fb123e23569` | 8,631 |
| [ripgrep](https://github.com/BurntSushi/ripgrep) | rust | `3e85c6c148fd` | 36,505 |
| [serde](https://github.com/serde-rs/serde) | rust | `0233d4172335` | 19,163 |
| [clap](https://github.com/clap-rs/clap) | rust | `275db34ea9ac` | 29,066 |
| [guzzle](https://github.com/guzzle/guzzle) | php | `99d8c546272f` | 13,407 |
| [symfony-console](https://github.com/symfony/console) | php | `47783db7f9ae` | 17,999 |
| [sinatra](https://github.com/sinatra/sinatra) | ruby | `2e3f79139154` | 4,540 |
| [jekyll](https://github.com/jekyll/jekyll) | ruby | `97c3bdc822df` | 8,921 |
## How the model is derived

For every column, the systems are ranked from best to worst, and the rating points are read from
the ranking so that the best 5% get 5 stars, the next 30% 4 stars, then 30% 3 stars, 30% 2 stars
and the worst 5% 1 star: the 5-star maximum is the 5th percentile, the 3-star maximum the 65th and
the 2-star maximum the 95th. The 4-star maximum stays the published limit. Where a percentile lands
on the wrong side of it (when most of the benchmark beats the published limit for 3 stars, say),
the point keeps its derived value, so that no band collapses and one tenth of a percent never
costs a whole star. Component independence and entanglement are calibrated from the 20 systems
whose top-level components depend on each other; with one component, independence is trivially
complete.

The result is the default model `spokeshave-2026.1` ([ADR 0012](adr/0012-first-calibrated-model.md)).
The uncalibrated `spokeshave-2026` stays available: set `model.name = "spokeshave-2026"` to keep
earlier ratings comparable.

## Reproducing it

```bash
uv run python scripts/benchmark.py fetch --cache ~/.cache/spokeshave-benchmark
uv run python scripts/benchmark.py measure --cache ~/.cache/spokeshave-benchmark
uv run python scripts/calibrate.py --base spokeshave-2026 --name spokeshave-2026.1
```

`fetch` needs network access once: it makes shallow clones at the pinned commits, without
submodules, LFS files or hooks. Nothing in a repository is ever run. Measuring the same commits
with the same Spokeshave version gives byte-identical result files, and the model file depends
on nothing but those results and the base model.

## Limits

- 31 systems is a small benchmark. A percentile between ranks is interpolated, so one system can
  move a point; adding systems is the most useful contribution.
- Open-source libraries and frameworks are not a random sample of all software.
- The architecture scales (component coupling, cohesion and the others) are not calibrated yet;
  they keep the published 4-star limits and the derived points.
- Measurement changes in Spokeshave (a resolver that finds more dependencies, a unit rule) change
  the results; a model names the Spokeshave version its results were measured with, and a
  recalibration is an ADR.

## Proposing a change

Add or replace repositories in `benchmark/repositories.toml` (leave `commit` empty and run
`scripts/benchmark.py pin` to pin the current head), then fetch, measure and calibrate, and open a
pull request with the new results and an ADR for the recalibration.
