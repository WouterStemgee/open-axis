"""Open Axis's built-in security and reliability rules (SPEC §9.3.1, §9.4).

A small rule set chosen for precision over recall. Rules match single lines of code (comments and
blank lines are skipped) with patterns per language; text inside a string literal is not code, so
only the credential rule looks there. The stand-in rules read comments instead: code that takes the
place of work it does not do usually says so. Their IDs are stable whichever engine runs
them: `security/open-axis/<rule>` and `reliability/open-axis/<rule>`. Severities here apply until
the CWE benchmark gives a finding its score (SPEC §9.3.3).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from open_axis.core.findings import Finding, Location, register
from open_axis.core.findings import Rule as RuleDocumentation
from open_axis.security.security import Located, fingerprints
from open_axis.sources.languages import LANGUAGES

PYTHON = ("python",)
SCRIPT = ("javascript", "typescript")
JVM = ("java", "kotlin")
ALL = tuple(language.name for language in LANGUAGES)

_PLACEHOLDER = re.compile(
    r"^(?:<[^>]*>|\$\{[^}]*\}|\{\{[^}]*\}\}|%\(?\w*\)?s|x{4,}|\*{4,}|changeme|change[-_]?me|"
    r"example\w*|dummy\w*|placeholder\w*|password\w*|secret\w*|redacted|todo|null|none|test\w*)$",
    re.IGNORECASE,
)

# Published test vectors, which tests copy verbatim and no one uses as a credential: the HOTP and
# TOTP seeds of RFC 4226 and RFC 6238 (20, 32 and 64 bytes) as text, hex and base32. Gitleaks
# already ignores the example keys of cloud providers' documentation.
TEST_VECTORS = (
    "12345678901234567890",
    "12345678901234567890123456789012",
    "1234567890123456789012345678901234567890123456789012345678901234",
    "3132333435363738393031323334353637383930",
    "3132333435363738393031323334353637383930313233343536373839303132",
    "31323334353637383930313233343536373839303132333435363738393031323334353637383930"
    "313233343536373839303132333435363738393031323334",
    "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
    "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZA",
    "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    "GEZDGNBVGY3TQOJQGEZDGNA",
)


@dataclass(frozen=True)
class Rule:
    """A built-in rule: patterns per language, and patterns that clear a match on the same line."""

    model: str
    name: str
    title: str
    cwe: tuple[int, ...]
    severity: str
    patterns: dict[tuple[str, ...], tuple[re.Pattern[str], ...]]
    unless: tuple[re.Pattern[str], ...] = ()
    requires: tuple[re.Pattern[str], ...] = ()  # must also appear somewhere on the line
    in_strings: bool = False  # whether a match wholly inside a string literal counts
    # Clears a match from the lines around it: the lines and the 1-based line number.
    cleared: Callable[[Sequence[str], int], bool] | None = None
    comments: tuple[re.Pattern[str], ...] = ()  # patterns on comments, in every language
    shipped_only: bool = False  # leaves test and demonstration code alone

    @property
    def rule_id(self) -> str:
        return f"{self.model}/open-axis/{self.name}"

    def matches(self, language: str, line: str) -> bool:
        hit = self._hit(language, line)
        return hit is not None and self._kept(line) and _credible(hit.groupdict())

    def _hit(self, language: str, line: str) -> re.Match[str] | None:
        """The first match of the language's patterns on the line that is code."""
        quoted = [] if self.in_strings else [found.span() for found in _STRING.finditer(line)]
        hits = (hit for pattern in self.of(language) for hit in pattern.finditer(line))
        return next((hit for hit in hits if not _inside(hit, quoted)), None)

    def of(self, language: str) -> tuple[re.Pattern[str], ...]:
        """The rule's patterns for a language."""
        return next((found for names, found in self.patterns.items() if language in names), ())

    def reports(self, source: SourceFile, number: int) -> bool:
        """Whether the rule reports a line, its surroundings considered."""
        if not (self._in_code(source, number) or self._in_comment(source, number)):
            return False
        return self.cleared is None or not self.cleared(source.lines, number)

    def likely_in(self, source: SourceFile, text: str) -> bool:
        """Whether the rule can report the file: a pattern that matches a line matches the whole
        text too, so one search of the text spares most files most rules."""
        if self.shipped_only and not source.shipped:
            return False
        return any(pattern.search(text) for pattern in (*self.of(source.language), *self.comments))

    def _in_code(self, source: SourceFile, number: int) -> bool:
        return number in source.code_lines and self.matches(
            source.language, source.lines[number - 1]
        )

    def _in_comment(self, source: SourceFile, number: int) -> bool:
        said = source.comment_on(number) if self.comments else ""
        return any(pattern.search(said) for pattern in self.comments)

    def _kept(self, line: str) -> bool:
        """No `unless` pattern clears the line, and every `requires` pattern is on it."""
        return not any(pattern.search(line) for pattern in self.unless) and all(
            pattern.search(line) for pattern in self.requires
        )


_STRING = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`")


def _inside(hit: re.Match[str], quoted: list[tuple[int, int]]) -> bool:
    """Whether a match lies wholly inside one string literal."""
    return any(start < hit.start() and hit.end() < end for start, end in quoted)


def _credible(groups: dict[str, str | Any]) -> bool:  # Any: a match's groups
    """A credential match names the credential itself, and its value looks like one."""
    if _REFERENCE_NAME.search(groups.get("suffix") or ""):
        return False
    secret = groups.get("value")
    return secret is None or _looks_secret(secret)


# Names that hold where a credential lives or how it is used, not the credential itself.
_REFERENCE_NAME = re.compile(
    r"(?i)(?:url|uri|path|file|dir|name|header|pattern|regex|template|arn|id|field|label|"
    r"length|type|env|var|prompt|hint|policy|rule|kind|scope|event)s?$"
)
# Values that are a location, a pattern, a template or a name in parts (`auth.password.reset`,
# `security/secret`) rather than a credential.
_REFERENCE_VALUE = re.compile(
    r"^[a-z]+(?:[-_./:][a-z]+)+$|^(?:[a-z][a-z0-9+.-]*://|arn:|~?/|\.{1,2}/|\^)|\$$|\{\{|\$\{|%s|\{\}|"
    r"\.(?:html?|txt|json|ya?ml|pem|key|crt|env|toml|ini|cfg|conf)$",
    re.IGNORECASE,
)


def _looks_secret(value: str) -> bool:
    """A literal that could be a credential: not a placeholder, not a path, URL, pattern or
    template, and not a plain word (it holds a digit, or a symbol other than `-` and `_`), so
    labels and option names are left alone."""
    if _PLACEHOLDER.match(value) or _REFERENCE_VALUE.search(value):
        return False
    if value.rstrip("=") in TEST_VECTORS:
        return False
    return any(char.isdigit() for char in value) or any(
        not char.isalnum() and char not in "-_" for char in value
    )


def _p(*patterns: str) -> tuple[re.Pattern[str], ...]:
    # Multiline, so that a pattern that matches a line also matches the text that holds it.
    return tuple(re.compile(pattern, re.MULTILINE) for pattern in patterns)


# -- swallowed exceptions ----------------------------------------------------------------------

_COMMENT_START = re.compile(r"^\s*(?://|/\*|\*|#)")
_TRAILING_COMMENT = re.compile(r"(?://|/\*|#).*$")
_TRY = re.compile(r"^\s*try\b")


def _explained(lines: Sequence[str], number: int) -> bool:
    """Whether a comment explains an empty catch: after it on its line, on the line above, or on
    the line above the `try` it closes (SPEC §9.4)."""
    line = lines[number - 1]
    if _TRAILING_COMMENT.search(_STRING.sub('""', line).split("catch", 1)[-1]):
        return True
    opened = _try_line(lines, number)
    return any(_COMMENT_START.match(lines[at - 2]) for at in {number, opened} if at > 1)


def _try_line(lines: Sequence[str], number: int) -> int:
    """The line of the `try` an empty catch closes: the nearest one above at the same indent."""
    indent = _indent(lines[number - 1])
    for at in range(number, 0, -1):
        if _TRY.match(lines[at - 1]) and _indent(lines[at - 1]) <= indent:
            return at
    return number


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


# -- stand-in code ------------------------------------------------------------------------------

# How a comment opens, and the words that may come before the verb.
_OPENS = (
    r"(?i)(?:^[ \t]*|[/*#({][ \t]*)"
    r"(?:todo:?\s+)?(?:for now,?\s+)?(?:(?:we(?:'ll| will)?|just)\s+)*"
)
_ARTICLES = r"(?:(?:an?|the|some|this|async|slow|real|remote|external|empty|successful)\s+)*"
# The work that is only simulated: a call to something outside the program, or the wait for it.
_SERVICE = (
    r"(?:api|backend|server|network|https?|database|db|requests?|responses?|fetch\w*|uploads?|"
    r"uploading|payments?|purchases?|checkout|e-?mails?|submission|submitting|sending|saving|"
    r"loading|processing|delay|latency)\b"
)
_REAL_APP = (
    r"(?i:\bin (?:an? )?(?:real|actual)(?:[- ](?:world|life))? "
    r"(?:app|application|implementation|project|product|scenario|system|service)\b)"
)

_SQL = r"(?i:\b(?:select\s.+\sfrom|insert\s+into|update\s.+\sset|delete\s+from)\b)"

RULES: tuple[Rule, ...] = (
    Rule(
        "security",
        "hardcoded-credential",
        "A password, secret, key or token written as a literal in code.",
        (798,),
        "high",
        {
            ALL: _p(
                r"(?i)(?:^|[\s{,(;$@*&]|['\"])[\w.]*(?:password|passwd|secret|api_?key|access_?key|"
                r"auth_?token|private_?key|client_?secret)(?P<suffix>\w*)['\"]?"
                r"(?:\s*:\s*&?'?\w*\s*[\w.<>\[\]?]+)?\s*(?::=|=|:)\s*['\"]"
                r"(?P<value>[^'\"\s]{8,})['\"]"
            )
        },
        unless=_p(r"(?i)os\.environ|getenv|process\.env|System\.getenv|ENV\["),
        in_strings=True,
    ),
    Rule(
        "security",
        "weak-hash",
        "MD5 or SHA-1 used as a hash function; both are broken for security purposes.",
        (328,),
        "medium",
        {
            PYTHON: _p(
                r"\bhashlib\.(?:md5|sha1)\(", r"\bhashlib\.new\(\s*['\"](?i:md5|sha-?1)['\"]"
            ),
            SCRIPT: _p(r"\bcreateHash\(\s*['\"](?i:md5|sha-?1)['\"]"),
            JVM: _p(r"MessageDigest\.getInstance\(\s*\"(?i:MD5|SHA-?1)\""),
            ("go",): _p(r"\b(?:md5|sha1)\.(?:New|Sum)\("),
            ("csharp",): _p(r"\b(?:MD5|SHA1)\.Create\("),
        },
        unless=_p(r"usedforsecurity\s*=\s*False"),
    ),
    Rule(
        "security",
        "tls-verification-disabled",
        "TLS certificate or host name verification is turned off.",
        (295,),
        "high",
        {
            PYTHON: _p(
                r"\bverify\s*=\s*False\b", r"ssl\._create_unverified_context\(", r"\bCERT_NONE\b"
            ),
            SCRIPT: _p(
                r"\brejectUnauthorized\s*:\s*false\b",
                r"NODE_TLS_REJECT_UNAUTHORIZED['\"]?\]?\s*=\s*['\"]?0",
            ),
            ("go",): _p(r"\bInsecureSkipVerify\s*:\s*true\b"),
            JVM: _p(r"\b(?:NoopHostnameVerifier|ALLOW_ALL_HOSTNAME_VERIFIER)\b"),
            ("csharp",): _p(r"ServerCertificate(?:Custom)?ValidationCallback\s*=.*=>\s*true"),
        },
        # Imports, and comparisons that check for the insecure setting, are not the setting.
        unless=_p(r"^\s*import\s", r"(?:==|!=|\bis\b(?:\s+not)?)\s*(?:ssl\.)?CERT_NONE"),
    ),
    Rule(
        "security",
        "command-injection",
        "A shell command built from non-literal input.",
        (78,),
        "high",
        {
            PYTHON: _p(
                r"\bsubprocess\.\w+\(\s*(?:f['\"]|[^'\"\s,)][^,)]*[+%]|[^,)]*\.format\().*\bshell\s*=\s*True",
                r"\bos\.(?:system|popen)\(\s*(?:f['\"]|[^'\")\s][^)]*|['\"][^'\"]*['\"]\s*(?:\+|%|\.format))",
            ),
            SCRIPT: _p(
                # `exec` of child_process; a regular expression's `.exec` is not a command.
                r"(?:(?<![.\w])|(?<=child_process\.)|(?<=childProcess\.)|(?<=\bcp\.))"
                r"exec(?:Sync)?\(\s*(?:`[^`]*\$\{|[^'\"`)\s][^)]*\+|['\"][^'\"]*['\"]\s*\+)"
            ),
            ("go",): _p(
                r"exec\.Command\(\s*\"(?:sh|bash)\"\s*,\s*\"-c\"\s*,\s*(?:[^\")\s]|\"[^\"]*\"\s*\+)"
            ),
        },
    ),
    Rule(
        "security",
        "code-injection",
        "Code evaluated from a non-literal string.",
        (95,),
        "high",
        {
            PYTHON: _p(r"(?<![.\w])(?<!def\s)(?:eval|exec)\s*\(\s*[^)\s'\"]"),
            SCRIPT: _p(
                r"(?<![.\w])(?<!function\s)eval\s*\(\s*[^)\s'\"`]", r"\bnew\s+Function\s*\("
            ),
        },
        # A method named eval or exec: a typed parameter, or a signature that opens a body.
        unless=_p(
            r"\b(?:eval|exec)\s*\(\s*\w+\s*:\s*\w",
            r"^\s*(?:(?:public|private|protected|static|async|override)\s+)*(?:eval|exec)"
            r"\s*\([^)]*\)\s*(?::[^=;{]+)?\{\s*$",
        ),
    ),
    Rule(
        "security",
        "sql-injection",
        "An SQL statement built by string formatting or concatenation.",
        (89,),
        "high",
        {
            PYTHON: _p(
                r"\.(?:execute|executemany|raw)\(\s*(?:f['\"]|['\"][^'\"]*['\"]\s*(?:%|\+|\.format\())"
            ),
            SCRIPT: _p(r"\.(?:query|execute|raw)\(\s*`[^`]*\$\{"),
            JVM: _p(
                r"\b(?:executeQuery|executeUpdate|execute|prepareStatement|createQuery)\(\s*\"[^\"]*\"\s*\+"
            ),
            ("go",): _p(
                r"\.(?:Query|QueryRow|Exec)(?:Context)?\(\s*(?:\w+\s*,\s*)?(?:fmt\.Sprintf\(|\"[^\"]*\"\s*\+)"
            ),
        },
        requires=_p(_SQL),
    ),
    Rule(
        "security",
        "unsafe-deserialization",
        "Data deserialized with a mechanism that can run code.",
        (502,),
        "high",
        {
            PYTHON: _p(
                r"\b(?:pickle|cPickle|dill|marshal)\.loads?\(",
                r"\byaml\.(?:unsafe_)?load\(",
            ),
            JVM: _p(r"\bnew\s+ObjectInputStream\("),
        },
        unless=_p(r"SafeLoader|safe_load|CSafeLoader|BaseLoader"),
    ),
    Rule(
        "security",
        "debug-enabled",
        "Debug mode switched on in application code.",
        (489,),
        "medium",
        {PYTHON: _p(r"\.run\(.*\bdebug\s*=\s*True\b", r"^\s*DEBUG\s*=\s*True\b")},
        unless=_p(r"\basyncio\.run\(|\bloop\.run"),  # asyncio's debug mode, not a web server's
    ),
    Rule(
        "reliability",
        "bare-except",
        "An `except:` clause without an exception type, which also catches exits and interrupts.",
        (396,),
        "low",
        {PYTHON: _p(r"^\s*except\s*:")},
    ),
    Rule(
        "reliability",
        "mutable-default-argument",
        "A mutable default argument, shared between calls.",
        (665,),
        "low",
        {
            PYTHON: _p(
                r"^\s*(?:async\s+)?def\s+\w+\(.*=\s*(?:\[\]|\{\}|list\(\)|dict\(\)|set\(\))\s*[,)]"
            )
        },
    ),
    Rule(
        "reliability",
        "swallowed-exception",
        "An exception caught and ignored without a word.",
        (390,),
        "low",
        {
            PYTHON: _p(r"^\s*except\b[^:]*:\s*pass\s*$"),  # a comment saying why clears it
            SCRIPT: _p(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}"),
        },
        cleared=_explained,
    ),
    Rule(
        "reliability",
        "simulated-call",
        "A call that is only simulated, as its comment says: nothing is sent, saved or paid.",
        (670,),
        "medium",
        {},
        comments=_p(
            _OPENS + r"(?:simulat(?:e|es|ing)|pretend(?:s|ing)?(?: to)?)\s+" + _ARTICLES + _SERVICE,
            _OPENS + r"(?:fak(?:e|es|ing)|mock(?:s|ing)?)\s+" + _ARTICLES + r"(?:\w+\s+)?"
            r"(?:calls?|delay|latency)\b",
        ),
        shipped_only=True,
    ),
    Rule(
        "reliability",
        "placeholder-implementation",
        "Code that stands in for what, in its own words, a real application would do.",
        (670,),
        "low",
        {SCRIPT: _p(r"\balert\(\s*['\"`][^'\"`]*" + _REAL_APP)},
        comments=_p(_REAL_APP),
        shipped_only=True,
    ),
)
RULES_BY_ID = {rule.rule_id: rule for rule in RULES}
# Code that takes the place of work it does not do. A change check reports these rules on their
# own when nobody names models (SPEC §11.1).
STAND_IN_RULES = (
    "reliability/open-axis/simulated-call",
    "reliability/open-axis/placeholder-implementation",
)

_GUIDANCE = {
    "hardcoded-credential": "Read the value from the environment or a secret store, rotate the "
    "credential if it was ever committed, and keep it out of the repository.",
    "weak-hash": "Use SHA-256 or better; for passwords use a password hash (Argon2, scrypt, "
    "bcrypt). For non-security checksums, say so explicitly (Python: usedforsecurity=False).",
    "tls-verification-disabled": "Keep certificate verification on; trust a private CA by "
    "adding it to the trust store instead of switching verification off.",
    "command-injection": "Pass arguments as a list without a shell, or validate the input "
    "against an allow-list before it reaches the command.",
    "code-injection": "Do not evaluate strings as code; parse the data you need (for example "
    "with a JSON parser or ast.literal_eval) or dispatch through a fixed table.",
    "sql-injection": "Use parameterised queries or the query builder's placeholders; never "
    "format values into SQL text.",
    "unsafe-deserialization": "Deserialize untrusted data with a data-only format (JSON, "
    "yaml.safe_load) or verify its integrity before loading.",
    "debug-enabled": "Turn debug mode off in code that can be deployed; enable it through "
    "configuration in development only.",
    "bare-except": "Catch the specific exceptions you expect, or `Exception` at most.",
    "mutable-default-argument": "Default to None and create the list or dictionary inside "
    "the function.",
    "swallowed-exception": "Handle the exception, log it, or let it propagate; if ignoring it "
    "is right, say why in a comment.",
    "simulated-call": "Make the real call and show its real result. If you cannot, never show "
    "success: make the feature say it does not work yet, and tell the user. Removing the comment "
    "fixes nothing.",
    "placeholder-implementation": "Build what the comment says is missing, or tell the user what "
    "does not work yet. Removing the comment fixes nothing.",
}
for _rule in RULES:
    register(
        RuleDocumentation(
            _rule.rule_id, _rule.model, _rule.name, _rule.title, _GUIDANCE[_rule.name]
        )
    )
register(
    RuleDocumentation(
        "security/secret",
        "security",
        "Secret",
        "A secret (a key, token or password that a secret scanner recognises) in the code.",
        "Remove it from the code and from git history, rotate it, and load it from the "
        "environment or a secret store.",
    )
)


_HASH = re.compile(r"#.*$")
_SLASHES = re.compile(r"(?://|/\*).*$")
_COMMENT_MARKERS = {"python": _HASH, "ruby": _HASH, "php": _TRAILING_COMMENT}


@dataclass(frozen=True)
class SourceFile:
    """A file to scan: its path, language, lines and the line numbers that hold code."""

    path: str
    language: str
    lines: Sequence[str]
    code_lines: frozenset[int]
    shipped: bool = True  # part of the product: neither test nor demonstration code

    def comment_on(self, number: int) -> str:
        """The comment on a line (SPEC §9.4): a line without code as a whole, which includes the
        lines of a Python docstring; else what follows a marker outside every string literal."""
        line = self.lines[number - 1]
        if number not in self.code_lines:
            return line
        blanked = _STRING.sub(lambda literal: " " * len(literal.group()), line)
        found = _COMMENT_MARKERS.get(self.language, _SLASHES).search(blanked)
        return line[found.start() :] if found else ""


# Directories, and Storybook's files, whose code shows how something looks or works: simulating a
# service is their purpose.
_DEMONSTRATION = re.compile(
    r"(?:^|/)(?:_?(?:examples?|demos?|samples?|tutorials?|playgrounds?|showcases?|stories|"
    r"mocks?|fixtures?)/|[^/]+\.stories\.\w+$)",
    re.IGNORECASE,
)


def demonstrates(path: str) -> bool:
    """Whether a path holds demonstration code (SPEC §9.4)."""
    return _DEMONSTRATION.search(path) is not None


def scan(
    files: Iterable[SourceFile], model: str, disabled: frozenset[str] = frozenset()
) -> list[Finding]:
    """Findings of the built-in rules of one model in the given files."""
    sources, rules = list(files), _rules(model, disabled)
    hits = [hit for source in sources for hit in _hits(source, rules)]
    prints = _fingerprints(hits, sources)
    return [_finding(hit, digest) for hit, digest in zip(hits, prints, strict=True)]


Hit = tuple[Rule, SourceFile, int]


def _rules(model: str, disabled: frozenset[str]) -> list[Rule]:
    return [rule for rule in RULES if rule.model == model and rule.rule_id not in disabled]


def _hits(source: SourceFile, rules: list[Rule]) -> list[Hit]:
    """Each rule that reports a line of the file, line by line."""
    likely = _likely(source, rules)
    numbers = range(1, len(source.lines) + 1) if likely else ()
    return [
        (rule, source, number)
        for number in numbers
        for rule in likely
        if rule.reports(source, number)
    ]


def _likely(source: SourceFile, rules: list[Rule]) -> list[Rule]:
    text = "\n".join(source.lines)
    return [rule for rule in rules if rule.likely_in(source, text)]


def _fingerprints(hits: list[Hit], sources: list[SourceFile]) -> list[str]:
    texts = {source.path: source.lines for source in sources}
    return fingerprints((Located(rule.rule_id, src.path, line) for rule, src, line in hits), texts)


def _finding(hit: Hit, digest: str) -> Finding:
    rule, source, line = hit
    return Finding(
        fingerprint=digest,
        rule=rule.rule_id,
        model=rule.model,
        prop=None,
        severity=rule.severity,
        location=Location(source.path, line, line),
        message=rule.title,
        cwe=rule.cwe,
    )
