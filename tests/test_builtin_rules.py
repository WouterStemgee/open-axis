"""Built-in security and reliability rules: what they flag and what they leave alone."""

from __future__ import annotations

import time

import pytest

from open_axis.security.builtin_rules import RULES_BY_ID, SourceFile, scan

CASES = [
    # (rule, language, line, flagged)
    ("security/open-axis/hardcoded-credential", "python", 'DB_PASSWORD = "s3cr3t-Pa55w0rd"', True),
    (
        "security/open-axis/hardcoded-credential",
        "typescript",
        "const apiKey = 'AKIA1234567890XYZ';",
        True,
    ),
    ("security/open-axis/hardcoded-credential", "go", 'clientSecret := "0123456789abcdef"', True),
    (
        "security/open-axis/hardcoded-credential",
        "python",
        'password = os.environ["DB_PASSWORD"]',
        False,
    ),
    ("security/open-axis/hardcoded-credential", "python", 'password = "<your-password>"', False),
    ("security/open-axis/hardcoded-credential", "python", 'if password == "abcdefghij":', False),
    ("security/open-axis/hardcoded-credential", "python", 'password_field = "password"', False),
    ("security/open-axis/hardcoded-credential", "python", 'token = "short"', False),
    ("security/open-axis/weak-hash", "python", "digest = hashlib.md5(data).hexdigest()", True),
    ("security/open-axis/weak-hash", "python", "hashlib.sha1(data, usedforsecurity=False)", False),
    ("security/open-axis/weak-hash", "javascript", "crypto.createHash('sha1')", True),
    ("security/open-axis/weak-hash", "java", 'MessageDigest.getInstance("MD5")', True),
    ("security/open-axis/weak-hash", "java", 'MessageDigest.getInstance("SHA-256")', False),
    (
        "security/open-axis/tls-verification-disabled",
        "python",
        "requests.get(url, verify=False)",
        True,
    ),
    (
        "security/open-axis/tls-verification-disabled",
        "python",
        "requests.get(url, verify=True)",
        False,
    ),
    (
        "security/open-axis/tls-verification-disabled",
        "go",
        "&tls.Config{InsecureSkipVerify: true}",
        True,
    ),
    (
        "security/open-axis/tls-verification-disabled",
        "typescript",
        "{ rejectUnauthorized: false }",
        True,
    ),
    (
        "security/open-axis/command-injection",
        "python",
        'subprocess.run(f"ls {path}", shell=True)',
        True,
    ),
    (
        "security/open-axis/command-injection",
        "python",
        'subprocess.run("ls -l", shell=True)',
        False,
    ),
    ("security/open-axis/command-injection", "python", "subprocess.run(['ls', path])", False),
    ("security/open-axis/command-injection", "python", 'os.system("rm " + name)', True),
    ("security/open-axis/command-injection", "javascript", "exec(`git log ${ref}`)", True),
    ("security/open-axis/command-injection", "javascript", "exec('git status')", False),
    ("security/open-axis/code-injection", "python", "result = eval(expression)", True),
    ("security/open-axis/code-injection", "python", "model.eval()", False),
    ("security/open-axis/code-injection", "python", "ast.literal_eval(text)", False),
    ("security/open-axis/code-injection", "javascript", "const f = new Function(body);", True),
    (
        "security/open-axis/sql-injection",
        "python",
        'cursor.execute(f"SELECT * FROM users WHERE id = {uid}")',
        True,
    ),
    (
        "security/open-axis/sql-injection",
        "python",
        'cursor.execute("SELECT * FROM users WHERE id = %s", (uid,))',
        False,
    ),
    (
        "security/open-axis/sql-injection",
        "typescript",
        "db.query(`SELECT * FROM t WHERE a = ${a}`)",
        True,
    ),
    (
        "security/open-axis/sql-injection",
        "java",
        'stmt.executeQuery("SELECT * FROM t WHERE a = " + a)',
        True,
    ),
    (
        "security/open-axis/sql-injection",
        "go",
        'db.Query(fmt.Sprintf("SELECT * FROM t WHERE a = %s", a))',
        True,
    ),
    ("security/open-axis/unsafe-deserialization", "python", "obj = pickle." + "loads(blob)", True),
    (
        "security/open-axis/unsafe-deserialization",
        "python",
        "yaml.load(text, Loader=yaml.SafeLoader)",
        False,
    ),
    ("security/open-axis/unsafe-deserialization", "python", "yaml.load(text)", True),
    ("security/open-axis/debug-enabled", "python", "app.run(host='0.0.0.0', debug=True)", True),
    ("reliability/open-axis/bare-except", "python", "    except:", True),
    ("reliability/open-axis/bare-except", "python", "    except ValueError:", False),
    (
        "reliability/open-axis/mutable-default-argument",
        "python",
        "def add(item, bucket=[]):",
        True,
    ),
    (
        "reliability/open-axis/mutable-default-argument",
        "python",
        "def add(item, bucket=None):",
        False,
    ),
    ("reliability/open-axis/swallowed-exception", "python", "    except OSError: pass", True),
    ("reliability/open-axis/swallowed-exception", "typescript", "} catch (e) {}", True),
]


_CREDENTIAL = "security/open-axis/hardcoded-credential"
# Lines from the independent review: references to credentials are not credentials, and
# credentials in PHP, Ruby and typed declarations are found.
REVIEW_CASES = [
    (_CREDENTIAL, "python", 'PASSWORD_RESET_URL = "/auth/password-reset"', False),
    (_CREDENTIAL, "python", 'secret_name = "prod/payments/db"', False),
    (_CREDENTIAL, "python", 'SECRET_ARN = "arn:aws:secretsmanager:eu-west-1:1:secret:x"', False),
    (_CREDENTIAL, "python", 'WEBHOOK_SECRET_HEADER = "X-Hub-Signature-256"', False),
    (_CREDENTIAL, "python", 'PASSWORD_PATTERN = "^(?=.*[A-Z]).{8,}$"', False),
    (_CREDENTIAL, "python", 'private_key_path = "~/.ssh/id_rsa"', False),
    (_CREDENTIAL, "python", 'password_template = "emails/reset.html"', False),
    (_CREDENTIAL, "php", '$db_password = "S3cr3t!pass";', True),
    (_CREDENTIAL, "ruby", '@api_key = "ak_9f8e7d6c5b4a"', True),
    (_CREDENTIAL, "kotlin", 'val password: String = "S3cr3t!pass"', True),
    (_CREDENTIAL, "typescript", 'const apiKey: string = "ak_9f8e7d6c5b4a";', True),
    (_CREDENTIAL, "python", 'password: str = "S3cr3t!pass"', True),
    (_CREDENTIAL, "rust", 'let api_key: &str = "ak_9f8e7d6c5b4a";', True),
    ("security/open-axis/code-injection", "python", "    def eval(self, batch):", False),
    ("security/open-axis/code-injection", "python", "    async def exec(self, query):", False),
    ("security/open-axis/code-injection", "typescript", "  eval(node: Node): number {", False),
    (
        "security/open-axis/tls-verification-disabled",
        "java",
        "import org.apache.http.conn.ssl.NoopHostnameVerifier;",
        False,
    ),
    (
        "security/open-axis/tls-verification-disabled",
        "python",
        "if ctx.verify_mode == ssl.CERT_NONE:",
        False,
    ),
    (
        "security/open-axis/tls-verification-disabled",
        "python",
        "ctx.verify_mode = ssl.CERT_NONE",
        True,
    ),
    (
        "security/open-axis/command-injection",
        "javascript",
        "const m = re.exec(prefix + line);",
        False,
    ),
    ("security/open-axis/command-injection", "javascript", "child_process.exec(`rm ${p}`);", True),
    ("security/open-axis/debug-enabled", "python", "asyncio.run(main(), debug=True)", False),
    (
        "security/open-axis/unsafe-deserialization",
        "python",
        "yaml.load(f, Loader=yaml.BaseLoader)",
        False,
    ),
    (
        "reliability/open-axis/swallowed-exception",
        "python",
        "except KeyError: pass  # absent is fine",
        False,
    ),
]


@pytest.mark.parametrize(("rule", "language", "line", "flagged"), CASES + REVIEW_CASES)
def test_rule(rule: str, language: str, line: str, flagged: bool) -> None:
    assert RULES_BY_ID[rule].matches(language, line) is flagged


def test_scan_reports_code_lines_only_with_stable_fingerprints() -> None:
    lines = ['# password = "s3cr3t-Pa55w0rd"', 'password = "s3cr3t-Pa55w0rd"', "x = 1"]
    source = SourceFile("app/config.py", "python", lines, frozenset({2, 3}))

    first = scan([source], "security")
    moved = scan(
        [SourceFile("app/config.py", "python", ["", *lines], frozenset({3, 4}))], "security"
    )

    assert [(f.rule, f.location.start_line, f.cwe) for f in first] == [
        ("security/open-axis/hardcoded-credential", 2, (798,))
    ]
    assert moved[0].location.start_line == 3
    assert moved[0].fingerprint == first[0].fingerprint


def test_disabled_rules_are_skipped() -> None:
    source = SourceFile("a.py", "python", ["eval(x)"], frozenset({1}))
    assert scan([source], "security", frozenset({"security/open-axis/code-injection"})) == []


_SWALLOWED = "reliability/open-axis/swallowed-exception"


def _swallowed(language: str, code: str) -> list[int]:
    lines = code.split("\n")
    source = SourceFile("a", language, lines, frozenset(range(1, len(lines) + 1)))
    return [finding.location.start_line for finding in scan([source], "reliability")]


@pytest.mark.parametrize(
    ("code", "flagged"),
    [
        ("try { a(); } catch {}", [1]),
        ("try { a(); } catch {} // storage a private window blocks", []),
        ("// storage a private window blocks\ntry { a(); } catch {}", []),
        (
            "function f() {\n  // best effort: reporting must never throw\n"
            "  try {\n    a();\n  } catch {}\n}",
            [],
        ),
        ("function f() {\n  try {\n    a();\n  } catch {}\n}", [4]),
        ("const s = `(function(){try{go()}catch(e){}})()`;", []),
        ("const s = `catch {}`; try { a(); } catch {}", [1]),
    ],
)
def test_a_catch_that_says_why_or_is_not_code_is_not_swallowed(
    code: str, flagged: list[int]
) -> None:
    assert _swallowed("typescript", code) == flagged


def test_a_python_except_explained_on_the_line_above_is_not_swallowed() -> None:
    explained = "try:\n    a()\n# absent is fine\nexcept KeyError: pass\n"
    silent = "try:\n    a()\nexcept KeyError: pass\n"

    assert (_swallowed("python", explained), _swallowed("python", silent)) == ([], [3])


# Text inside a string literal is not code: the rule table's own patterns were three open highs.
_HASH = "hashlib." + "md5(data)"


@pytest.mark.parametrize(
    ("rule", "language", "line", "flagged"),
    [
        ("security/open-axis/weak-hash", "python", f'help = "never call {_HASH}"', False),
        ("security/open-axis/weak-hash", "python", f'print("sum", {_HASH})', True),
        ("security/open-axis/weak-hash", "python", f'log("{_HASH}"); {_HASH}', True),
        (
            "security/open-axis/tls-verification-disabled",
            "javascript",
            'process.env["NODE_TLS_REJECT_' + 'UNAUTHORIZED"] = "0"',
            True,  # starts inside a string but is an assignment
        ),
        (_CREDENTIAL, "python", 'SECRET_RULE = "security/secret"', False),
        (_CREDENTIAL, "typescript", 'passwordKey: "auth.password.reset"', False),
        (_CREDENTIAL, "python", 'db_password = "hunter2' + '/prod"', True),
    ],
)
def test_strings_and_names_are_not_code(rule: str, language: str, line: str, flagged: bool) -> None:
    assert RULES_BY_ID[rule].matches(language, line) is flagged


def test_a_long_word_does_not_slow_the_credential_rule_down() -> None:
    line = f'password = "{"a" * 5000}!"'
    started = time.perf_counter()

    RULES_BY_ID[_CREDENTIAL].matches("python", line)

    assert time.perf_counter() - started < 1  # exponential before, microseconds now
