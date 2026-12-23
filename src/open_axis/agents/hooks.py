"""The hook contract: one command for every agent runtime (SPEC §12.1-§12.5, ADR 0003, ADR 0007)."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from open_axis.agents import budget
from open_axis.agents.budget import TIME_BUDGET, within_budget
from open_axis.agents.session import SessionState, load, save, session_key
from open_axis.assessment.change import (
    CODE_BREAKDOWN,
    DEPENDENCY_RULES,
    MIXED_ROLES,
    STAND_INS,
    CheckResult,
    detect_change,
    run_check,
)
from open_axis.assessment.queries import guardrails_check
from open_axis.core import files, git
from open_axis.core.config import Config, ConfigError, load_config
from open_axis.core.findings import counted, one_line, visible
from open_axis.core.model import Model, load_model
from open_axis.reports.report import render_text

EVENTS = ("session-start", "prompt", "post-edit", "stop", "pre-commit", "pre-push")
RUNTIMES = ("claude-code", "codex", "generic", "git")
PROFILE = Path(".open-axis") / "profile.md"
PROFILE_LIMIT = 1000
MAX_UTF8_BYTES = 4  # per character
SKIPPED = f"open-axis: check skipped: {TIME_BUDGET}"
POST_EDIT_BUDGET = 2.0  # seconds (SPEC §12.2)
NUDGES = {
    "guardrails": (
        "Open Axis: keep units short and focused, branching shallow, parameter lists small, and "
        "code in one place. Open Axis checks your change when you finish; you can check earlier "
        "with guardrails_quality_check or `open-axis check`. Resolve what your change introduced "
        "or worsened in production code. If you decide to keep something, say what and why. Fix "
        "security findings when the fix stays within your change; otherwise tell the user."
    ),
    "architecture_explorer": (
        "Open Axis: prefer the open-axis:architecture-explorer agent over a generic explorer for "
        "questions about code structure."
    ),
    "architecture_drift": (
        "Open Axis: before pushing or opening a pull request, run the architecture-drift skill; "
        "fix drift or explain why the new dependency is intended."
    ),
}


@dataclass
class HookOutcome:
    """What a hook wants the runtime to do. Every field is optional."""

    context: str | None = None  # added to the agent's context
    continue_with: str | None = None  # hand back to the agent once, with this report
    user_message: str | None = None  # shown to the user
    text: str | None = None  # plain output for git and generic runtimes
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HookCall:
    """A normalised hook invocation."""

    event: str
    runtime: str
    payload: Mapping[str, Any]
    repo: Path
    config: Config
    stdin: str = ""
    environ: Mapping[str, str] = field(default_factory=dict)

    @property
    def session_id(self) -> str:
        return str(self.payload.get("session_id") or self.payload.get("sessionId") or "unknown")

    @property
    def budget(self) -> float:
        return float(self.config.get("agent", "budget_seconds"))

    def model(self) -> Model:
        return load_model(
            str(self.config.get("model", "name")), self.config.get("model", "thresholds") or None
        )


def run_hook(
    event: str,
    runtime: str,
    stdin_text: str,
    environ: Mapping[str, str],
    *,
    cwd: Path | None = None,
) -> str:
    """Run one hook and return what to print. Never raises: hooks fail open (SPEC §12.1).

    The repository is the payload's `cwd`, else `cwd`, else the process directory.
    """
    try:
        outcome = _dispatch(event, runtime, stdin_text, environ, cwd=cwd)
    except Exception as error:
        outcome = HookOutcome(
            user_message=f"open-axis: check skipped: {type(error).__name__}: {error}"
        )
    if outcome is None:
        # Codex needs a JSON object from a Stop hook that exits 0, even when it has nothing to say.
        return "{}\n" if runtime == "codex" and event == "stop" else ""
    return render(outcome, event, runtime)


def _parse(stdin_text: str) -> dict[str, Any]:
    try:
        payload = json.loads(stdin_text) if stdin_text.strip() else {}
    except (ValueError, RecursionError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _dispatch(
    event: str,
    runtime: str,
    stdin_text: str,
    environ: Mapping[str, str],
    *,
    cwd: Path | None,
) -> HookOutcome | None:
    if environ.get("OPEN_AXIS_DISABLE", "").strip().lower() in ("1", "true", "yes", "on"):
        return None
    payload = _parse(stdin_text)  # git passes ref lines, not JSON: an empty payload
    repo = git.repo_root(Path(str(payload.get("cwd") or cwd or os.getcwd())))
    if repo is None:
        return None
    try:
        config = load_config(repo, environ)
    except ConfigError as error:
        return HookOutcome(user_message=f"open-axis: check skipped: {error}")
    if not config.get("agent", "enabled"):
        return None
    call = HookCall(event, runtime, payload, repo, config, stdin_text, environ)
    _announce(call)
    return _HANDLERS[event](call)


def _announce(call: HookCall) -> None:
    """Start the budget of a hook that checks code (SPEC §12.1)."""
    if call.event in budget.SUPERVISED:
        limit = POST_EDIT_BUDGET if call.event == "post-edit" else call.budget
        budget.announce(limit, render(HookOutcome(user_message=SKIPPED), call.event, call.runtime))


def _session(call: HookCall) -> SessionState:
    """The session's state; its first hook records the baseline of already changed files."""
    state = load(session_key(call.session_id, call.repo))
    if state.start_head is None and not state.touched:
        state.start_head = git.head(call.repo) or ""
        state.touched = _changed_hashes(call.repo, call.config)
    return state


def _budgeted_session(call: HookCall) -> SessionState | None:
    """The session state, or ``None`` when recording the baseline fails or takes too long; the
    nudges matter more than the baseline."""
    try:
        return within_budget(call.budget, lambda: _session(call))
    except Exception:  # fail open
        return None


def _on_session_start(call: HookCall) -> HookOutcome | None:
    state = _budgeted_session(call)
    if state is not None:
        save(state)
    return None


def _on_prompt(call: HookCall) -> HookOutcome | None:
    state = _budgeted_session(call)
    queued = None
    if state is not None:
        state.continued_since_prompt = False
        queued, state.queued_note = state.queued_note, None
        save(state)
    parts = [*_nudges(call), *([queued] if queued else [])]
    return HookOutcome(context="\n\n".join(parts)) if parts else None


_CODEX_NUDGES = {
    # Only Claude Code plugins have agents: other runtimes are pointed at the skill.
    "architecture_explorer": (
        "Open Axis: for questions about code structure, use the explore-architecture skill "
        "(the dependency graph) before reading code at random."
    ),
}


def _nudges(call: HookCall) -> list[str]:
    enabled = call.config.get("agent", "nudges")
    texts = [
        text if call.runtime == "claude-code" else _CODEX_NUDGES.get(name, text)
        for name, text in NUDGES.items()
        if enabled.get(name)
    ]
    profile = _profile_guidance(call.repo) if enabled.get("profile") else None
    return [*texts, *([profile] if profile else [])]


def _profile_guidance(repo: Path) -> str | None:
    """The team's guidance, quoted (SPEC §16.5); a profile behind a symbolic link is not read."""
    content = files.read(repo, PROFILE, PROFILE_LIMIT * MAX_UTF8_BYTES)
    if content is None:
        return None
    text = visible(content.decode("utf-8", "replace").strip())[:PROFILE_LIMIT]
    text = text.replace('"""', '\\"\\"\\"')  # keep the quoted block closed (SPEC §16.5)
    return f'Team guidance from .open-axis/profile.md (quoted):\n"""\n{text}\n"""' if text else None


def _on_post_edit(call: HookCall) -> HookOutcome | None:
    if not call.config.get("agent", "post_edit"):
        return None
    paths = [path for path in _edited_paths(call) if (call.repo / path).is_file()]
    if not paths:
        return None
    lines = within_budget(POST_EDIT_BUDGET, lambda: _post_edit_findings(call, paths))
    if not lines:
        return None
    return HookOutcome(context="Open Axis found in the file you just edited:\n" + "\n".join(lines))


def _post_edit_findings(call: HookCall, paths: list[str]) -> list[str]:
    model = call.model()
    lines = []
    for path in paths:
        content = (call.repo / path).read_text(encoding="utf-8", errors="replace")
        result = guardrails_check(call.repo, call.config, model, path, content=content)
        lines += [f"- {finding.where} {finding.message}" for finding in result.findings]
    return lines


_PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update) File: (?P<path>.+)$", re.MULTILINE)


def _edited_paths(call: HookCall) -> list[str]:
    """Edited files: Claude Code's ``file_path``, or every file of a Codex ``apply_patch``
    (whose paths are relative to the session's working directory)."""
    tool_input = call.payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return []
    raw = tool_input.get("file_path")
    if isinstance(raw, str):
        candidates = [raw]
    else:
        command = str(tool_input.get("command") or "")
        candidates = [match.group("path").strip() for match in _PATCH_FILE.finditer(command)]
    cwd = Path(str(call.payload.get("cwd") or call.repo))
    paths = [_repository_relative(call.repo, cwd, raw) for raw in candidates]
    return list(dict.fromkeys(path for path in paths if path))


def _repository_relative(repo: Path, cwd: Path, raw: str) -> str | None:
    path = Path(raw.replace("\\", "/")) if os.sep == "/" else Path(raw)
    absolute = path if path.is_absolute() else cwd / path
    try:
        relative = absolute.resolve().relative_to(repo.resolve())
    except (ValueError, OSError):
        return None
    return None if ".." in relative.parts else relative.as_posix()


def _on_stop(call: HookCall) -> HookOutcome | None:
    mode = call.config.get("agent", "mode")
    state = _session_or_fresh(call)
    if mode == "off":
        save(state)
        return None
    checked = within_budget(call.budget, lambda: _stop_check(call, state))
    if checked is None:
        save(state)
        return HookOutcome(user_message=SKIPPED)
    result, fingerprint = checked
    outcome = _stop_outcome(call, state, result, fingerprint) if result is not None else None
    save(state)
    return outcome


def _session_or_fresh(call: HookCall) -> SessionState:
    state = load(session_key(call.session_id, call.repo))
    if state.start_head is None and not state.touched:
        state.start_head = ""  # no baseline was recorded: every changed file counts
    return state


def _stop_check(call: HookCall, state: SessionState) -> tuple[CheckResult | None, str]:
    """Check the change when this session touched it, and fingerprint it (SPEC §12.2)."""
    if not _session_touched(call, state):
        return (None, "")
    change = detect_change(call.repo, call.config.get("project", "base") or None, staged=False)
    models = _stop_models(call.config)
    result = run_check(call.repo, call.config, call.model(), change, models=models)
    return (result, change_fingerprint(call.repo, result))


def _stop_models(config: Config) -> tuple[str, ...]:
    """The models of `agent.models`; new cycles, forbidden dependencies and stand-in code; and the
    code-breakdown and mixed-roles rules unless `agent.code_breakdown` or `agent.mixed_roles` is
    off."""
    rules = {CODE_BREAKDOWN: "code_breakdown", MIXED_ROLES: "mixed_roles"}
    return (
        *config.get("agent", "models"),
        *DEPENDENCY_RULES,
        STAND_INS,
        *(rule for rule, key in rules.items() if config.get("agent", key)),
    )


def _stop_outcome(
    call: HookCall, state: SessionState, result: CheckResult, fingerprint: str
) -> HookOutcome | None:
    worse = [f for f in result.findings if f.change in ("introduced", "worsened")]
    if fingerprint in state.reported:
        return None
    if not worse:
        return _without_findings(state, result, fingerprint)
    report = render_text(result, int(call.config.get("agent", "max_findings")))
    verdict = "failed" if result.failed else "passed"
    summary = f"open-axis: {counted(len(worse), 'finding')} in this change ({verdict})"
    already_active = bool(call.payload.get("stop_hook_active")) or state.continued_since_prompt
    state.reported.append(fingerprint)
    if call.config.get("agent", "mode") == "notify" or already_active:
        state.queued_note = report
        return HookOutcome(
            user_message=summary + "; the report goes to the agent with your next prompt"
        )
    state.continued_since_prompt = True
    return HookOutcome(continue_with=report, user_message=summary)


def _without_findings(
    state: SessionState, result: CheckResult, fingerprint: str
) -> HookOutcome | None:
    """Nothing for the agent to fix; the user hears when the check missed something."""
    if not result.secrets_unknown:
        return None
    state.reported.append(fingerprint)
    return HookOutcome(user_message="open-axis: secrets were not checked: gitleaks failed")


def _session_touched(call: HookCall, state: SessionState) -> bool:
    if state.start_head and git.head(call.repo) not in (None, state.start_head):
        return True
    current = _changed_hashes(call.repo, call.config)
    return any(state.touched.get(path) != digest for path, digest in current.items())


def _changed_hashes(repo: Path, config: Config) -> dict[str, str]:
    """Content hashes of the files that differ from the base, from one `git diff` call.

    Without a base revision the check treats every file as added, so the baseline is taken
    against `HEAD`, or against the empty tree in a repository without commits.
    """
    try:
        ref = git.resolve_base_ref(repo, config.get("project", "base") or None)
    except git.BaseRefError:
        ref = None
    base = git.merge_base(repo, ref) if ref else None
    base = base or git.head(repo) or git.empty_tree(repo)
    with git.diff_session(repo, staged=False) as diff:
        files = git.changed_files(repo, base, diff)
    return {item.path: _file_hash(repo / item.path) for item in files}


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "deleted"


def change_fingerprint(repo: Path, result: CheckResult) -> str:
    """SHA-256 of sorted (path, base content, working content) of changed files (SPEC §12.2)."""
    base = result.change.base
    files = sorted(result.change.files, key=lambda change: change.path)
    old_paths = [item.base_path or item.path for item in files]
    blobs = git.read_blobs(repo, base, old_paths) if base else {}
    parts = []
    for item, old_path in zip(files, old_paths, strict=True):
        blob = blobs.get(old_path)
        base_hash = hashlib.sha256(blob).hexdigest() if blob is not None else "none"
        parts.append(f"{item.path}\0{base_hash}\0{_file_hash(repo / item.path)}")
    return hashlib.sha256("\n".join(parts).encode("utf-8", "surrogateescape")).hexdigest()


def _on_pre_commit(call: HookCall) -> HookOutcome | None:
    base = call.config.get("project", "base") or None
    result = within_budget(
        call.budget,
        lambda: run_check(
            call.repo, call.config, call.model(), detect_change(call.repo, base, staged=True)
        ),
    )
    return _git_outcome(call, [result] if result is not None else None)


_ZERO = re.compile(r"^0+$")
_REF_LINE_FIELDS = 4


def _on_pre_push(call: HookCall) -> HookOutcome | None:
    """Check the commits being pushed, from the ref lines git passes on stdin (SPEC §12.10)."""
    targets = _push_targets(call)
    if not targets:
        return None
    results = within_budget(call.budget, lambda: [_push_check(call, *pair) for pair in targets])
    return _git_outcome(call, results)


def _push_targets(call: HookCall) -> list[tuple[str, str]]:
    """(local, remote) commits from git's stdin lines `<local ref> <local sha> <remote ref>
    <remote sha>`, or from the pre-commit framework's `PRE_COMMIT_TO_REF`/`PRE_COMMIT_FROM_REF`."""
    pushes = [line.split() for line in call.stdin.splitlines()]
    targets = [
        (fields[1], fields[3])
        for fields in pushes
        if len(fields) == _REF_LINE_FIELDS and not _ZERO.match(fields[1])
    ]
    to_ref = call.environ.get("PRE_COMMIT_TO_REF")
    if not targets and to_ref:
        targets = [(to_ref, call.environ.get("PRE_COMMIT_FROM_REF") or "0")]
    return targets


def _push_check(call: HookCall, local: str, remote: str) -> CheckResult:
    configured = call.config.get("project", "base") or None
    base = configured if _ZERO.match(remote) or not git.rev_exists(call.repo, remote) else remote
    change = detect_change(call.repo, base, staged=False, head=local)
    return run_check(call.repo, call.config, call.model(), change)


def _git_outcome(call: HookCall, results: list[CheckResult] | None) -> HookOutcome:
    if results is None:
        return HookOutcome(text=SKIPPED)
    limit = int(call.config.get("agent", "max_findings"))
    return HookOutcome(text="\n".join(render_text(result, limit) for result in results))


_HANDLERS: dict[str, Callable[[HookCall], HookOutcome | None]] = {
    "session-start": _on_session_start,
    "prompt": _on_prompt,
    "post-edit": _on_post_edit,
    "stop": _on_stop,
    "pre-commit": _on_pre_commit,
    "pre-push": _on_pre_push,
}


def render(outcome: HookOutcome, event: str, runtime: str) -> str:
    """Render an outcome in the runtime's hook output format."""
    if runtime in ("git", "generic"):
        return _plain(outcome)
    return json.dumps(_structured(outcome, event), ensure_ascii=False) + "\n"


def _plain(outcome: HookOutcome) -> str:
    parts = [outcome.text, outcome.continue_with, outcome.context, _notice(outcome)]
    return "\n".join(part for part in parts if part) + "\n"


def _notice(outcome: HookOutcome) -> str | None:
    """The user's line: an error in it may quote the repository, so it stays one line."""
    return one_line(outcome.user_message) if outcome.user_message else None


_EVENT_NAMES = {
    "session-start": "SessionStart",
    "prompt": "UserPromptSubmit",
    "post-edit": "PostToolUse",
    "stop": "Stop",
}


def _structured(outcome: HookOutcome, event: str) -> dict[str, Any]:
    output: dict[str, Any] = {}
    if outcome.continue_with:
        output |= {"decision": "block", "reason": outcome.continue_with}
    if outcome.context and event in ("session-start", "prompt", "post-edit"):
        output["hookSpecificOutput"] = {
            "hookEventName": _EVENT_NAMES[event],
            "additionalContext": outcome.context,
        }
    if outcome.user_message:
        output["systemMessage"] = _notice(outcome)
    return output
