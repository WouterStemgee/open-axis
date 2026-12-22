# Releasing

Releases are cut by maintainers from `main`. Every release is built and signed in GitHub Actions;
nothing is published from a laptop.

## Steps

1. Make sure `main` is green and `CHANGELOG.md` lists everything under `Unreleased`.
2. Open a pull request that:
   - sets the version in `pyproject.toml` (for example `0.2.0`) and runs `uv lock`,
   - moves the `Unreleased` entries to a new section `## [0.2.0] - YYYY-MM-DD`,
   - updates the plugin to the same version: the `version` fields of
     `plugins/open-axis/.claude-plugin/plugin.json`, `plugins/open-axis/.codex-plugin/plugin.json`,
     `plugins/open-axis-desktop/manifest.json` and `.claude-plugin/marketplace.json`,
     `OPEN_AXIS_PLUGIN_VERSION` in
     `plugins/open-axis/bin/open-axis-run`,
   - updates every pinned version in the documentation (`open-axis@v<version>` and the pre-commit
     `rev:`) to the same version. `uv run pytest tests/test_plugin.py` names each file that still
     has another one.

   Between releases the plugin and the documentation keep the latest released version, so they
   always name a tag that exists.
3. Merge it, then tag the merge commit and push the tag:

   ```bash
   git switch main && git pull --ff-only
   git tag -a v0.2.0 -m "v0.2.0"    # use -s instead of -a to sign the tag
   git push origin v0.2.0
   ```

4. The [release workflow](.github/workflows/release.yml) checks that the tag matches the package
   version, runs the tests, builds the wheel and sdist and packs the Claude Desktop extension
   (`open-axis-<version>.mcpb`), attests their provenance, and creates the GitHub release with the
   files attached.
5. After the release, open a pull request that sets the version to the next development version
   (for example `0.3.0.dev0`).

## PyPI

Publishing to PyPI uses [trusted publishing](https://docs.pypi.org/trusted-publishers/), so no API
token is stored anywhere. It is switched off until a maintainer with a PyPI account has:

1. created a pending trusted publisher on PyPI for project `open-axis`, repository
   `WouterStemgee/open-axis`, workflow `release.yml`, environment `pypi`;
2. created the `pypi` environment in the repository settings (with required reviewers);
3. set the repository variable `PYPI_PUBLISHING` to `true`.

Until then, releases are installable from GitHub, as the [README](README.md#quick-start) shows.
