"""The languages Open Axis measures: file extensions, test conventions and import syntax."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True)
class Language:
    """A supported programming language. `imports` is a pattern for the start of a line that
    declares an import, include or package, which duplication leaves out."""

    name: str
    extensions: tuple[str, ...]
    test_globs: tuple[str, ...]
    imports: str


_C_FAMILY_IMPORTS = r"#include|#import"
_JS_IMPORTS = r"import |export \* from |export \{|(?:const |let |var )[^=]*=\s*require\("
# `using` also starts statements, which are code: `using (var x = Open())`, `using var x = Open();`.
_CSHARP_IMPORTS = r"namespace |(?:global )?using (?!\(|[\w.<>?, \[\]]+ \w+\s*=)"
_JS_TEST_GLOBS = (
    "*.test.*",
    "*.spec.*",
    "**/__tests__/**",
    "**/__mocks__/**",
)

LANGUAGES: tuple[Language, ...] = (
    Language("python", (".py",), ("test_*.py", "*_test.py", "conftest.py"), r"import |from "),
    Language(
        "typescript",
        (".ts", ".tsx", ".mts", ".cts"),
        _JS_TEST_GLOBS,
        _JS_IMPORTS,
    ),
    Language(
        "javascript",
        (".js", ".jsx", ".mjs", ".cjs"),
        _JS_TEST_GLOBS,
        _JS_IMPORTS + r"|require\(",
    ),
    Language(
        "java",
        (".java",),
        ("*Test.java", "*Tests.java", "*IT.java", "**/src/test/**", "**/src/*Test/**"),
        r"import |package ",
    ),
    Language(
        "kotlin",
        (".kt", ".kts"),
        ("*Test.kt", "*Tests.kt", "**/src/test/**", "**/src/*Test/**"),
        r"import |package ",
    ),
    Language(
        "csharp",
        (".cs",),
        (
            "*Test.cs",
            "*Tests.cs",
            "**/*.Tests/**",
            "**/*.Test/**",
            "**/*.UnitTests/**",
            "**/*.IntegrationTests/**",
            "**/*.FunctionalTests/**",
            "**/*.Specs/**",
            "**/UnitTests/**",
            "**/IntegrationTests/**",
            "**/FunctionalTests/**",
        ),
        _CSHARP_IMPORTS,
    ),
    Language("go", (".go",), ("*_test.go",), r"import |package "),
    Language("rust", (".rs",), ("**/tests/**",), r"use |mod |extern crate "),
    Language(
        "php",
        (".php",),
        ("*Test.php", "**/Tests/**"),
        r"use |namespace |require|include",
    ),
    Language(
        "ruby",
        (".rb",),
        ("*_spec.rb", "*_test.rb", "**/spec/**"),
        r"require |require_relative ",
    ),
    Language("c", (".c", ".h"), ("test_*.c", "*_test.c"), _C_FAMILY_IMPORTS),
    Language(
        "cpp",
        (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx"),
        ("test_*.cpp", "*_test.cpp", "*_test.cc"),
        _C_FAMILY_IMPORTS,
    ),
    Language("swift", (".swift",), ("*Tests.swift", "*Test.swift", "**/Tests/**"), r"import "),
    Language(
        "scala",
        (".scala",),
        ("*Test.scala", "*Spec.scala", "**/src/test/**"),
        r"import |package ",
    ),
    Language("dart", (".dart",), ("*_test.dart",), r"import |export |part "),
)

COMMON_TEST_GLOBS: tuple[str, ...] = (
    "**/test/**",
    "**/tests/**",
    "**/testing/**",
    "**/spec/**",
)

_BY_EXTENSION: dict[str, Language] = {
    extension: language for language in LANGUAGES for extension in language.extensions
}
_BY_NAME: dict[str, Language] = {language.name: language for language in LANGUAGES}


def language_for(path: str) -> Language | None:
    """Return the language of a repository-relative path, or ``None`` if it is not code."""
    return _BY_EXTENSION.get(PurePosixPath(path).suffix.lower())


def language_named(name: str) -> Language | None:
    """Return the language with this configuration name."""
    return _BY_NAME.get(name)
