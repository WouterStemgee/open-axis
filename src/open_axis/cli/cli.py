"""Command-line entry point (SPEC §13)."""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path

from open_axis import __version__
from open_axis.assessment.change import (
    DEFAULT_CHECKS,
    ROLE_RULES,
    CheckResult,
    detect_change,
    run_check,
)
from open_axis.assessment.queries import record_fixed, triaged, with_triage
from open_axis.assessment.system import (
    SystemResult,
    analyse_repository,
    ratings_dict,
    render_ratings_text,
    render_system_text,
    system_json,
    working_snapshot,
)
from open_axis.cli import cli_agent, cli_architecture, cli_findings, cli_reports
from open_axis.cli.cli_findings import at_least_one, listed
from open_axis.cli.setup import add_agent_instructions, diagnose, initialise
from open_axis.core import git
from open_axis.core.config import MODELS, Config, ConfigError, load_config
from open_axis.core.findings import RULES, Finding, FindingIdError, severity_rank
from open_axis.core.model import Model, ModelError, load_model
from open_axis.open_source import ai_inventory, open_source, sbom
from open_axis.reports import report
from open_axis.reports.objectives import evaluate
from open_axis.security.findings_models import store_sarif
from open_axis.security.sarif import SarifError
from open_axis.security.security import FINDINGS_MODELS
from open_axis.triage.prioritise import context_of, prioritised

EXIT_OK = 0
EXIT_FAIL_ON = 1
EXIT_USAGE = 2
EXIT_INTERNAL = 3
EXIT_BROKEN_PIPE = 141  # what a shell reports for a program the closed pipe stopped


class UsageError(Exception):
    """Wrong arguments or environment; exit with status 2."""


_USAGE_ERRORS = (
    UsageError,
    FindingIdError,
    ConfigError,
    ModelError,
    git.BaseRefError,
    cli_agent.CommandError,
    git.PartialCloneError,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="open-axis",
        description="Open, local-first code quality guardrails for coding agents.",
    )
    parser.add_argument("--version", action="version", version=f"open-axis {__version__}")
    parser.add_argument("-C", "--repo", type=Path, default=Path.cwd(), help="repository to analyse")
    parser.add_argument("--network", action="store_true", help="allow network access for this run")
    parser.add_argument(
        "--verbose", action="store_true", help="show the traceback of an internal error"
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    _add_check(commands)
    _add_simple(
        commands, "analyze", "analyse the whole system and write .open-axis/reports/latest.json"
    )
    ratings = _add_simple(commands, "ratings", "show maintainability ratings")
    ratings.add_argument("--format", choices=("text", "json"), default="text")
    cli_findings.add_parser(commands)
    cli_findings.add_subsets(ratings)
    explain = commands.add_parser("explain", help="explain a rule")
    explain.add_argument("rule", choices=sorted(RULES))
    init = _add_simple(
        commands, "init", "write open-axis.toml and ignore local state in .gitignore"
    )
    init.add_argument("--agents-md", action="store_true", help="add instructions to AGENTS.md")
    health = commands.add_parser(
        "open-source", help="the dependency inventory and its open-source health"
    )
    health.add_argument("--format", choices=("text", "json"), default="text")
    bom = commands.add_parser("sbom", help="write an SBOM of the dependency inventory")
    bom.add_argument("--format", choices=sbom.FORMATS, default="cyclonedx-json")
    bom.add_argument("--output", type=Path, help="write to this file instead of standard output")
    sarif = commands.add_parser(
        "import-sarif", help="import a SARIF file as security or reliability findings"
    )
    sarif.add_argument("file", type=Path)
    sarif.add_argument("--model", choices=FINDINGS_MODELS, default="security")
    _add_simple(commands, "doctor", "show configuration, languages and available capabilities")
    _COMMANDS.update(cli_agent.register(commands))
    cli_architecture.add_parsers(commands)
    cli_reports.add_parsers(commands)
    return parser


def _add_simple(
    commands: argparse._SubParsersAction[argparse.ArgumentParser], name: str, text: str
) -> argparse.ArgumentParser:
    return commands.add_parser(name, help=text, description=text)


def _add_check(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    check = commands.add_parser("check", help="check the current change against its base revision")
    check.add_argument("--base", help="base branch (default: from configuration, then origin/HEAD)")
    check.add_argument(
        "--staged", action="store_true", help="judge the index instead of the working tree"
    )
    check.add_argument(
        "--models",
        help=f"comma-separated models to run: {', '.join(MODELS)} (default: maintainability, "
        "security, open-source, and architecture's cycles, forbidden dependencies, flat and "
        "mixed directories)",
    )
    check.add_argument(
        "--fail-on",
        help="comma-separated: objectives, architecture, or a severity (low ... critical)",
    )
    _add_check_output(check)


def _add_check_output(check: argparse.ArgumentParser) -> None:
    check.add_argument("--format", choices=report.FORMATS, default="text")
    check.add_argument(
        "--out", type=Path, help="also write feedback.md, <model>.json, junit.xml, report.sarif"
    )
    check.add_argument(
        "--sarif-models",
        help="comma-separated models whose findings go into report.sarif (default: all checked)",
    )
    check.add_argument("--detail-level", choices=("default", "full"), default="default")
    check.add_argument("--max-findings", type=at_least_one, help="default: agent.max_findings (10)")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_OK
    _use_utf8_output()
    try:
        return _run(args)
    except _USAGE_ERRORS as error:
        print(f"open-axis: {error}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as error:  # an internal error must still exit with the documented code
        hint = "" if args.verbose else " (--verbose shows the traceback)"
        if args.verbose:
            traceback.print_exc()
        print(f"open-axis: internal error: {type(error).__name__}: {error}{hint}", file=sys.stderr)
        return EXIT_INTERNAL


def _run(args: argparse.Namespace) -> int:
    """Run the command; a reader that stops early (`open-axis findings | head`) ends it quietly."""
    try:
        status = _COMMANDS[args.command](args)
        sys.stdout.flush()  # a reader that went away is noticed here, not when Python exits
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_BROKEN_PIPE
    return status


def _use_utf8_output() -> None:
    """Reports contain characters such as ≤ and →; never crash on a narrow console encoding."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def _repository(args: argparse.Namespace) -> tuple[Path, Config]:
    repo = git.repo_root(Path(args.repo).resolve())
    if repo is None:
        raise UsageError(f"not a git repository: {args.repo}")
    config = load_config(repo)
    if getattr(args, "network", False):  # `--network`: consent for this run (SPEC §16.2)
        config.values["network"]["enabled"] = True
    return repo, config


def _model(config: Config) -> Model:
    return load_model(str(config.get("model", "name")), config.get("model", "thresholds") or None)


def _cmd_check(args: argparse.Namespace) -> int:
    repo, config = _repository(args)
    # Validate before doing any work.
    models = None if args.models is None else tuple(_requested_models(args.models))
    sarif = _sarif_models(args.sarif_models)
    _fail_on_conditions(args.fail_on)
    change = detect_change(
        repo, args.base or config.get("project", "base") or None, staged=args.staged
    )
    result = run_check(repo, config, _model(config), change, models=models or DEFAULT_CHECKS)
    result.notes += [] if models else [_NOT_COVERED]
    limit = _limit(args, config)
    print(_render_check(result, args.format, limit), end="")
    if args.out:
        _write_outputs(args.out, result, (limit, sarif))
    return EXIT_FAIL_ON if _fail_on_matched(args.fail_on, result) else EXIT_OK


_NOT_COVERED = (
    "not checked: reliability, and new dependencies between components "
    "(name them: --models reliability,architecture)"
)


def _requested_models(text: str) -> list[str]:
    names = listed(text)
    unknown = [name for name in names if name not in MODELS]
    if unknown or not names:
        problem = f"unknown model: {', '.join(unknown)}" if unknown else "no model named"
        raise UsageError(f"{problem}; choose from {', '.join(MODELS)}")
    return names


def _sarif_models(text: str | None) -> list[str] | None:
    """The models for report.sarif: all (``None``) by default, none for `none`."""
    if text is None:
        return None
    return [] if text.strip() == "none" else _requested_models(text)


def _limit(args: argparse.Namespace, config: Config) -> int:
    if args.detail_level == "full":
        return sys.maxsize
    return int(args.max_findings or config.get("agent", "max_findings"))


def _render_check(result: CheckResult, fmt: str, limit: int) -> str:
    renderers: dict[str, Callable[[], str]] = {
        "text": lambda: report.render_text(result, limit),
        "json": lambda: report.render_json(result),
        "markdown": lambda: report.render_markdown(result, limit),
        "sarif": lambda: report.render_sarif(result.findings),
        "junit": lambda: report.render_junit(result),
        "github": lambda: report.render_github(result.findings),
    }
    return renderers[fmt]()


def _write_outputs(
    directory: Path, result: CheckResult, options: tuple[int, list[str] | None]
) -> None:
    """The CI files; `options` are the feedback's finding limit and the models whose findings go
    into the SARIF file (``None``: all)."""
    limit, sarif_models = options
    in_sarif = [
        finding
        for finding in result.findings
        if sarif_models is None or finding.model in sarif_models
    ]
    # A model's rules can run without its verdict (SPEC §11.1), so its findings count too.
    checked = {verdict.model for verdict in result.verdicts}
    checked |= {finding.model for finding in (*result.findings, *result.resolved)}
    files = {f"{name}.json": report.render_json(_only(result, name)) for name in sorted(checked)}
    files |= {
        "feedback.md": report.render_markdown(result, limit),
        "junit.xml": report.render_junit(result),
        "report.sarif": report.render_sarif(in_sarif),
    }
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():  # a file name that is not UTF-8 shows as on the console
        (directory / name).write_text(text, encoding="utf-8", errors="replace")


def _only(result: CheckResult, model: str) -> CheckResult:
    """One model's part of a check; the ratings are the maintainability model's."""

    def own(findings: list[Finding]) -> list[Finding]:
        return [finding for finding in findings if finding.model == model]

    return dataclasses.replace(
        result,
        findings=own(result.findings),
        unchanged=own(result.unchanged),
        resolved=own(result.resolved),
        verdicts=[verdict for verdict in result.verdicts if verdict.model == model],
        ratings=result.ratings if model == "maintainability" else {},
    )


FAIL_ON_SEVERITIES = ("low", "medium", "high", "critical")


def _fail_on_conditions(fail_on: str | None) -> list[str]:
    conditions = listed(fail_on or "")  # empty never fails, as the GitHub Action documents
    known = ("objectives", "architecture", *FAIL_ON_SEVERITIES)
    unknown = [item for item in conditions if item not in known]
    if unknown:
        raise UsageError(
            f"--fail-on: unknown condition {', '.join(unknown)}; choose from {', '.join(known)}"
        )
    return conditions


def _fail_on_matched(fail_on: str | None, result: CheckResult) -> bool:
    """Evaluate ``--fail-on`` (SPEC §11.4): any listed condition fails the command."""
    return any(_condition_holds(condition, result) for condition in _fail_on_conditions(fail_on))


def _condition_holds(condition: str, result: CheckResult) -> bool:
    worse = [finding for finding in result.findings if finding.change in ("introduced", "worsened")]
    if condition == "objectives":
        return result.failed
    if condition == "architecture":
        return any(finding.model == "architecture" for finding in worse)
    return result.secrets_unknown or any(_at_least(condition, finding) for finding in worse)


def _at_least(severity: str, finding: Finding) -> bool:
    """Whether a finding fails a check through `--fail-on` with a severity."""
    # Architecture findings fail a check only through `--fail-on architecture`, and findings on
    # file roles never through a severity (SPEC §11.4).
    counts = finding.model != "architecture" and finding.rule not in ROLE_RULES
    return counts and severity_rank(finding.severity) >= severity_rank(severity)


def _cmd_analyze(args: argparse.Namespace) -> int:
    repo, config = _repository(args)
    result = analyse_repository(repo, config, _model(config))
    record_fixed(repo, result)
    result = with_triage(repo, result)
    target = repo / ".open-axis" / "reports" / "latest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(system_json(result), encoding="utf-8")
    print(render_system_text(result, limit=10), end="")
    print(f"\nreport: {target.relative_to(repo).as_posix()}")
    return EXIT_OK


def _cmd_ratings(args: argparse.Namespace) -> int:
    repo, config = _repository(args)
    result = with_triage(repo, analyse_repository(repo, config, _model(config)))
    subset = cli_findings.ratings_subset(result, args)
    if args.format == "json":
        print(json.dumps(subset or ratings_dict(result), indent=2, sort_keys=True))
    elif subset is not None:
        print(cli_findings.subset_text(subset), end="")
    else:
        print(render_ratings_text(result), end="")
    return EXIT_OK


def _cmd_findings(args: argparse.Namespace) -> int:
    repo, config = _repository(args)
    if args.action == "add":
        return cli_findings.add(repo, args)
    if args.history is not None:
        cli_findings.print_history(repo, args.history)
        return EXIT_OK
    result = analyse_repository(repo, config, _model(config))
    found = triaged(repo, result)
    if cli_findings.rank(args) == "prioritized":
        found = _prioritised(repo, config, (result, found))
    cli_findings.print_findings(repo, _selected_findings(args, found), args)
    return EXIT_OK


def _prioritised(
    repo: Path, config: Config, analysed: tuple[SystemResult, list[Finding]]
) -> list[Finding]:
    """Every model's findings in one order of what to do next (SPEC §9.6.4)."""
    result, found = analysed
    met = [name for name, item in evaluate(config, result).items() if item["status"] == "met"]
    months = int(config.get("architecture", "history_months"))
    base = config.get("project", "base") or None
    return prioritised(found, result.snapshot, context_of(repo, met, base, months))


def _selected_findings(args: argparse.Namespace, findings: list[Finding]) -> list[Finding]:
    minimum = severity_rank(args.severity) if args.severity else 0
    return [
        finding
        for finding in findings
        if (args.model is None or finding.model == args.model)
        and (args.property is None or finding.prop == args.property)
        and severity_rank(finding.severity) >= minimum
        and (finding.status in args.status if args.status else finding.status != "FIXED")
    ]


def _cmd_explain(args: argparse.Namespace) -> int:
    rule = RULES[args.rule]
    print(f"{rule.rule_id}: {rule.title}\n\n{rule.definition}\n\nHow to fix: {rule.guidance}")
    return EXIT_OK


def _cmd_init(args: argparse.Namespace) -> int:
    repo, _ = _repository(args)
    for line in initialise(repo):
        print(line)
    if args.agents_md:
        print(add_agent_instructions(repo))
    return EXIT_OK


def _cmd_doctor(args: argparse.Namespace) -> int:
    repo, config = _repository(args)
    for line in diagnose(repo, config):
        print(line)
    return EXIT_OK


def _cmd_open_source(args: argparse.Namespace) -> int:
    repo, config = _repository(args)
    snapshot = working_snapshot(repo, config, _model(config))
    result = open_source.analyse(snapshot, open_source.settings_of(config, repo))
    if args.format == "json":
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True, ensure_ascii=False))
        return EXIT_OK
    for item in result.assessments:
        risks = ", ".join(
            f"{dimension} {risk}" + (" (excluded)" if dimension in item.excluded else "")
            for dimension, risk in item.risks.items()
            if risk not in (None, "none")
        )
        print(
            f"{item.dependency.purl}  ({item.dependency.manifest})"
            + (f"  {risks}" if risks else "")
        )
    print(f"\nOpen-source health: {result.ratings.text()}")
    for note in result.notes:
        print(f"  {note}")
    _print_ai(result.ai)
    return EXIT_OK


def _print_ai(found: list[ai_inventory.Technology]) -> None:
    """The AI technology inventory, per category (SPEC §9.5.5)."""
    if not found:
        return
    print("\nAI technologies:")
    for key, title in ai_inventory.categories().items():
        members = [technology for technology in found if technology.category == key]
        if members:
            print(f"  {title}")
        for technology in members:
            print(f"    {technology.name}  ({', '.join(technology.manifests)})")


def _cmd_sbom(args: argparse.Namespace) -> int:
    """An SBOM of the whole inventory: transitive dependencies included (SPEC §9.5.4)."""
    repo, config = _repository(args)
    snapshot = working_snapshot(repo, config, _model(config))
    settings = dataclasses.replace(open_source.settings_of(config, repo), transitive=True)
    result = open_source.analyse(snapshot, settings)
    revision = git.head(repo)
    timestamp = sbom.utc(git.committed_at(repo))
    write = sbom.spdx if args.format == "spdx-json" else sbom.cyclonedx
    document = write(result, name=repo.name, revision=revision, timestamp=timestamp)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.write_text(text, encoding="utf-8")
        print(f"wrote {args.output}")
    return EXIT_OK


def _cmd_import_sarif(args: argparse.Namespace) -> int:
    repo, _ = _repository(args)
    try:
        target = store_sarif(repo, args.file, args.model)
    except (OSError, SarifError) as error:
        raise UsageError(f"{args.file}: {error}") from error
    print(f"imported {args.file} as {args.model} findings: {target.relative_to(repo).as_posix()}")
    return EXIT_OK


_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "check": _cmd_check,
    "analyze": _cmd_analyze,
    "ratings": _cmd_ratings,
    "findings": _cmd_findings,
    "explain": _cmd_explain,
    "init": _cmd_init,
    "doctor": _cmd_doctor,
    "import-sarif": _cmd_import_sarif,
    "open-source": _cmd_open_source,
    "sbom": _cmd_sbom,
    **cli_architecture.COMMANDS,
    **cli_reports.COMMANDS,
}
