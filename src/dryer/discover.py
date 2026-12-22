"""Find source files and decide which language each one is written in.

The extensions and the skipped directories match crapper and mutator, with
`.cljd` added because dry4clj reads it and `.swift` added for Swift.

C++ needs crapper (its reader parses the files), so the C++ rules come from
crapper too: generated files (`*.generated.h`, `*.gen.cpp`), Unreal build
and cache directories (`Intermediate`, `Binaries`, `Saved`, ...), and C++
test files (`*.spec.cpp`, `*Test.cpp`, `*Tests.cpp`, `Test/`, `*Tests`
modules). Without crapper, C++ files are still found and the scan says why
it skipped them.
"""

import os
from functools import lru_cache
from pathlib import Path

from dryer.crapper_link import ensure_crapper

EXTENSIONS = {
    ".clj": "clojure",
    ".cljc": "clojure",
    ".cljs": "clojure",
    ".cljd": "clojure",
    ".bb": "clojure",
    ".java": "java",
    ".go": "go",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".rs": "rust",
    ".py": "python",
    ".swift": "swift",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".h": "cpp",
    ".hh": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".inl": "cpp",
}

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "target",
    "dist",
    "build",
    "out",
    "coverage",
    ".metrics",
    "testdata",
    "__pycache__",
    ".clj-kondo",
}

TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "Tests"}

# One suffix list. Swift packages name XCTest files *Tests.swift.
_TEST_SUFFIXES = (
    "_test.go",
    "_test.clj",
    "_test.cljc",
    "_test.cljs",
    "_test.cljd",
    "_test.bb",
    ".test.ts",
    ".spec.ts",
    ".test.tsx",
    ".spec.tsx",
    ".test.mts",
    ".spec.mts",
    ".test.cts",
    ".spec.cts",
    "_test.py",
    "Tests.swift",
)


@lru_cache(maxsize=1)
def _crapper():
    try:
        return ensure_crapper()
    except ImportError:
        return None


def unreal_skip_dirs() -> frozenset[str]:
    crapper = _crapper()
    return frozenset() if crapper is None else crapper.unreal.SKIP_DIRS


def language_of(path: str | Path) -> str | None:
    file_path = Path(path)
    name = file_path.name
    if name.endswith(".d.ts"):
        return None
    language = EXTENSIONS.get(file_path.suffix)
    if language == "cpp" and _crapper() is not None and _crapper().unreal.is_generated_name(name):
        return None
    return language


def is_test_file(path: str | Path) -> bool:
    file_path = Path(path)
    name = file_path.name
    if name == "conftest.py" or name.endswith(_TEST_SUFFIXES):
        return True
    if name.startswith("test_") and name.endswith(".py"):
        return True
    if EXTENSIONS.get(file_path.suffix) == "cpp" and _crapper() is not None:
        if _crapper().discover.is_test_file(file_path):
            return True
    return any(part in TEST_DIRS for part in file_path.parts)


def _skipped_dir(name: str, include_tests: bool) -> bool:
    if name in SKIP_DIRS or name in unreal_skip_dirs():
        return True
    return not include_tests and name in TEST_DIRS


def _walk(root: Path, include_tests: bool) -> list[Path]:
    if not root.exists():
        return []
    if root.is_file():
        return [root]
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if not _skipped_dir(name, include_tests)]
        for name in filenames:
            path = Path(dirpath) / name
            if language_of(path) is None:
                continue
            if not include_tests and is_test_file(path):
                continue
            found.append(path)
    return found


def iter_source_files(roots: list[Path], include_tests: bool = False) -> list[Path]:
    files: set[Path] = set()
    for root in roots:
        for path in _walk(root, include_tests):
            files.add(path.resolve())
    return sorted(files, key=lambda path: path.as_posix())
