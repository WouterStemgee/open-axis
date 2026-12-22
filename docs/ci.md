# Continuous integration

Open Axis runs the same change check in CI as in your editor ([SPEC §12.11](SPEC.md#1211-ci)).
`open-axis check --out <dir>` writes:

- `feedback.md`, for a pull request comment;
- `report.sarif`, for code scanning (`--sarif-models` limits it to some models);
- `junit.xml`, for test reports;
- one `<model>.json` per checked model, with its verdict and findings.

`--fail-on` decides when the command exits with status 1:

| Condition | Fails when |
|---|---|
| `objectives` | a model's verdict fails, per §11.4 |
| `architecture` | an architecture rule is violated |
| `critical`, `high`, ... | a finding at that severity or worse is introduced |

When Gitleaks is installed but fails, secrets were not checked: the security verdict is `unknown`,
and `objectives` and every severity fail. The report's notes say so.

CI needs the history back to the base branch, to find the merge base: fetch it in full, or at
least deep enough.

## GitHub Actions

The action installs the Open Axis version that matches its own tag, so pin the action by tag or,
better, by commit. It then:

1. runs the check;
2. adds the feedback to the job summary;
3. uploads the security, reliability and open-source findings to code scanning;
4. keeps one pull request comment up to date.

```yaml
name: Open Axis
on:
  pull_request:
permissions: {}
jobs:
  open-axis:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write # the feedback comment
      security-events: write # the SARIF upload
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0
          persist-credentials: false
      - uses: WouterStemgee/open-axis@v0.13.0 # use a release tag, or better a commit SHA
        with:
          models: maintainability,security
          fail-on: objectives
          comment: "true"
```

| Input | Default | Meaning |
|---|---|---|
| `models` | `maintainability,security` | the models to check |
| `fail-on` | `objectives` | when the step fails; empty never fails |
| `comment` | `true` | post or update one pull request comment |
| `code-scanning-models` | `security,reliability,open-source` | the models whose findings become code scanning alerts; `none` for none |

Maintainability and architecture feedback goes into the comment and the job summary, not into code
scanning: an alert, and a review thread, for every guideline a change does not meet would bury the
security alerts. Add `maintainability` to `code-scanning-models` if you want them as alerts too.

On pull requests from forks, `GITHUB_TOKEN` cannot comment or upload SARIF. The action then skips
those two steps and still reports in the job summary.

## GitLab CI

```yaml
open-axis:
  image: ghcr.io/astral-sh/uv:python3.12-bookworm
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
  variables:
    GIT_DEPTH: 0
  script:
    - uv tool install "git+https://github.com/WouterStemgee/open-axis@v0.13.0"
    - export PATH="$HOME/.local/bin:$PATH"
    - git fetch origin "$CI_MERGE_REQUEST_TARGET_BRANCH_NAME"
    - >
      open-axis check --base "origin/$CI_MERGE_REQUEST_TARGET_BRANCH_NAME"
      --models maintainability,security --fail-on objectives --out open-axis
  artifacts:
    when: always
    paths: [open-axis/]
    reports:
      junit: open-axis/junit.xml
```

## Azure Pipelines

```yaml
trigger: none
pr:
  branches:
    include: [main]

pool:
  vmImage: ubuntu-latest

steps:
  - checkout: self
    fetchDepth: 0
  - script: |
      curl -LsSf https://astral.sh/uv/install.sh | sh
      export PATH="$HOME/.local/bin:$PATH"
      uv tool install "git+https://github.com/WouterStemgee/open-axis@v0.13.0"
      target="${SYSTEM_PULLREQUEST_TARGETBRANCH#refs/heads/}"
      open-axis check --base "origin/$target" --models maintainability,security \
        --fail-on objectives --out "$(Build.ArtifactStagingDirectory)/open-axis"
    displayName: Open Axis
  - task: PublishTestResults@2
    condition: always()
    inputs:
      testResultsFiles: $(Build.ArtifactStagingDirectory)/open-axis/junit.xml
  - publish: $(Build.ArtifactStagingDirectory)/open-axis
    condition: always()
    artifact: open-axis
```

## Anything else

Any CI that can run a shell command works the same way:

1. Install Open Axis: `uv tool install "git+https://github.com/WouterStemgee/open-axis@v0.13.0"`.
2. Fetch the base branch.
3. Run `open-axis check --base origin/<target> --fail-on objectives --out open-axis`.
4. Publish `open-axis/junit.xml` and `open-axis/report.sarif` wherever your CI shows them.

The check reads files and git history only; it needs no network access.

## Snapshots and reports in CI

To track trends, run `open-axis snapshot` after each merge to the main branch and keep the
snapshot as an artifact or commit it. `open-axis report` renders the trends
([SPEC §9.6.3](SPEC.md#963-trends-and-multi-repository-overviews)).
