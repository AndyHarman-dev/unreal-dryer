"""Command line for the multi-language duplication finder."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dryer.crapper_link import ensure_crapper
from dryer.discover import (
    SKIP_DIRS,
    TEST_DIRS,
    is_test_file,
    iter_source_files,
    language_of,
    unreal_skip_dirs,
)
from dryer.report import format_text, render_edn, write_metrics
from dryer.scan import find_duplicates, scan_files


def _skipped_directory_text() -> str:
    ordered = sorted(set(SKIP_DIRS) | set(TEST_DIRS) | unreal_skip_dirs())
    return ", ".join(ordered[:-1]) + ", and " + ordered[-1]


HELP = f"""\
Usage: dryer [options] [path-or-filter ...]

Find candidate duplicate code in Clojure, Java, Go, TypeScript, Rust,
Python, Swift, and C++. Each form is normalized — call and method names, operators,
and tree shape stay; local names, field names, and literals do not — and
compared with the other forms of the same language. The score is Jaccard
similarity of those structural fingerprints, the same score as dry4clj.

Prints a report and writes .metrics/dry.edn.

Languages: Clojure (.clj .cljc .cljs .cljd .bb), Java (.java), Go (.go),
TypeScript (.ts .tsx .mts .cts), Rust (.rs), Python (.py), Swift (.swift),
C++ (.cpp .cc .cxx .h .hh .hpp .hxx .inl; needs crapper).

Options:
  -h, --help                    Print this help and exit.
  --root <path>                 Project root. Metrics are written here.
                                Default: the current directory.
  -s, --source-root <path>      Walk this tree instead of the project root.
                                May be repeated.
  --changed                     Compare added and modified source files from
                                the nearest VCS (Git or Perforce), including
                                edits inside nested Git repos and submodules.
                                Exit 4 when it selects none: nothing ran.
  --include-tests               Compare test files and test directories too.
  --members                     C++: also compare the UPROPERTY bundles of
                                UCLASS/USTRUCT bodies, as their own kind of
                                candidate. Finds copy-pasted config bundles
                                that should be one shared USTRUCT.
  --jobs N                      Read files in N processes, default: one per
                                CPU. 1 reads them in this process.
  --threshold N                 Minimum similarity score, default 0.82.
  --min-lines N                 Minimum source lines in a candidate form,
                                default 4.
  --min-nodes N                 Minimum normalized syntax nodes, default 20.
  --format F                    text or edn, default text.
  --edn                         Same as --format edn.
  --text                        Same as --format text.

Arguments:
  path              File or directory to compare. Test paths are included when
                    you name them explicitly.
  filter            When the argument is not a path, only source files whose
                    path contains this text are compared.

With no paths, source files under the project root are compared. Directories
named {_skipped_directory_text()} are skipped, as are *_test.go, *.test.cts,
*.spec.cts, *.spec.ts, test_*.py, *_test.py, *Tests.swift, *.spec.cpp,
*Test.cpp and *Tests.cpp files, C++ under Test/ or a *Tests module, and
generated *.generated.h and *.gen.cpp files.

Clojure compares every top-level form except ns. The other languages compare
functions and methods. Swift also compares computed properties, including a
SwiftUI view body, a closure bound at file scope, and deinit. A form is only compared
with forms in the same language.

C++ compares function definitions, read by crapper's C++ reader with the
project's macros from .ubmode/unreal.toml. In Unreal code, logging, assert and
profiling macros used as statements are left out, LOCTEXT is a literal, and
boilerplate overrides (GetLifetimeReplicatedProps, StartupModule,
ShutdownModule, PostEditChangeProperty, PostEditChangeChainProperty,
IsDataValid, GetPrimaryAssetId) are not compared. Add names under
[dryer] ignore_functions in .ubmode/unreal.toml, or put // dryer:ignore on
the line above one function.

Exit codes:
  0  the report was written
  1  usage error, or .ubmode/unreal.toml cannot be used
  2  unknown output format
  4  --changed selected no source file; nothing was compared
"""


@dataclass
class Options:
    action: str
    message: str = ""
    exit_code: int = 0
    project_root: Path = field(default_factory=lambda: Path("."))
    source_roots: list[str] = field(default_factory=list)
    positionals: list[str] = field(default_factory=list)
    threshold: float = 0.82
    min_lines: int = 4
    min_nodes: int = 20
    format: str = "text"
    changed: bool = False
    include_tests: bool = False
    members: bool = False
    jobs: int = field(default_factory=lambda: os.cpu_count() or 1)


def _take(args: list[str], index: int, option: str) -> str:
    if index + 1 >= len(args) or not args[index + 1] or args[index + 1].startswith("-"):
        raise ValueError(f"{option} requires a value")
    return args[index + 1]


def _number(value: str, option: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"{option} requires a number") from exc


def _count(value: str, option: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"{option} requires an integer") from exc
    if parsed < 0:
        raise ValueError(f"{option} requires a non-negative integer")
    return parsed


def _jobs(value: str, option: str) -> int:
    return max(1, _count(value, option))


def _text(value: str, option: str) -> str:
    return value


# Options that take a value: field, conversion. `-s` may be repeated.
_VALUED = {
    "--root": ("project_root", lambda value, option: Path(value)),
    "--threshold": ("threshold", _number),
    "--min-lines": ("min_lines", _count),
    "--min-nodes": ("min_nodes", _count),
    "--format": ("format", _text),
    "--jobs": ("jobs", _jobs),
}
# Options without a value: field, value set.
_SWITCHES = {
    "--edn": ("format", "edn"),
    "--text": ("format", "text"),
    "--changed": ("changed", True),
    "--include-tests": ("include_tests", True),
    "--members": ("members", True),
}


def _apply(options: Options, args: list[str], index: int) -> int:
    """Apply the argument at `index`. The index of the next one."""

    arg = args[index]
    if arg in {"-s", "--source-root"}:
        options.source_roots.append(_take(args, index, arg))
        return index + 2
    if arg in _VALUED:
        name, convert = _VALUED[arg]
        setattr(options, name, convert(_take(args, index, arg), arg))
        return index + 2
    if arg in _SWITCHES:
        name, value = _SWITCHES[arg]
        setattr(options, name, value)
        return index + 1
    if arg.startswith("-"):
        raise ValueError(f"Unknown option: {arg}")
    options.positionals.append(arg)
    return index + 1


def parse_args(argv: list[str] | None = None) -> Options:
    args = list(sys.argv[1:] if argv is None else argv)
    if any(arg in {"-h", "--help"} for arg in args):
        return Options(action="help", message=HELP, exit_code=0)
    options = Options(action="scan")
    index = 0
    try:
        while index < len(args):
            index = _apply(options, args, index)
    except ValueError as exc:
        return Options(action="help", message=f"{exc}\n\n{HELP}", exit_code=1)
    if options.format not in {"text", "edn"}:
        return Options(
            action="format",
            message=f"Unknown format: {options.format}\n",
            exit_code=2,
        )
    return options


class GitStatusError(Exception):
    """git status could not be read. `code` is git's own status."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _git(root: Path, *args: str) -> bytes:
    command = ["git", "-C", os.fspath(root), *args]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode != 0:
        message = os.fsdecode(result.stderr).strip() or "git status failed"
        raise GitStatusError(result.returncode, message)
    return result.stdout


_P4CONFIG_FILES = ("p4config.txt", ".p4config")
# `--changed` could not select what changed, so nothing was compared. The
# same status as crapper.vcs.NOT_INSPECTED; kept here for runs without crapper.
NOT_INSPECTED = 4


def _is_perforce(root: Path) -> bool:
    """Recognize Perforce when crapper is missing, to give a dependency error."""

    forced = os.environ.get("UBMODE_VCS", "").strip().lower()
    if forced == "p4":
        return True
    if forced == "git":
        return False
    configured = os.environ.get("P4CONFIG", "").strip()
    names = (configured,) if configured else _P4CONFIG_FILES
    current = root.resolve()
    while True:
        if any((current / name).is_file() for name in names):
            return True
        if (current / ".git").exists() or current.parent == current:
            return False
        current = current.parent


def _changed_files(root: Path) -> list[Path]:
    """Added and modified files under `root`, as paths from the repo root.

    `-z` keeps spaces and non-ASCII names intact. A missing path, including a
    deletion, is left out. A rename is the new file only. Without a current
    crapper, fall back to dryer's own Git listing.
    """

    try:
        vcs = ensure_crapper().vcs
    except ImportError as exc:
        if _is_perforce(root):
            raise GitStatusError(1, f"Perforce change detection needs crapper: {exc}") from None
    else:
        if hasattr(vcs, "changed_files"):
            try:
                return vcs.changed_files(root, skip_dirs=SKIP_DIRS | unreal_skip_dirs())
            except vcs.VcsError as exc:
                raise GitStatusError(exc.code, str(exc)) from None
        if _is_perforce(root):
            raise GitStatusError(
                1,
                "Perforce change detection needs a newer crapper: update crapper, or pass "
                "the files explicitly instead of --changed.",
            )
    return _git_changed_files(root)


def _git_changed_files(root: Path) -> list[Path]:
    toplevel = Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").removesuffix(b"\n")))
    status = _git(
        root,
        "status",
        "--porcelain",
        "-z",
        "--no-renames",
        "--untracked-files=all",
        "--",
        ".",
    )
    root_resolved = root.resolve()
    found: list[Path] = []
    skip_dirs = SKIP_DIRS | unreal_skip_dirs()
    for entry in status.split(b"\0"):
        if len(entry) <= 3:
            continue
        candidate = toplevel / os.fsdecode(entry[3:])
        path = candidate.resolve()
        if path == root_resolved or not path.is_relative_to(root_resolved):
            continue
        if path.is_file():
            found.append(path)
        elif not candidate.is_symlink() and (path / ".git").exists():
            if skip_dirs.isdisjoint(path.relative_to(root_resolved).parts):
                found.extend(_git_changed_files(path))
    return found


def _positionals(root: Path, args: list[str]) -> tuple[list[Path], list[str]]:
    existing: list[Path] = []
    filters: list[str] = []
    for arg in args:
        candidate = Path(arg)
        if not candidate.is_absolute():
            candidate = root / arg
        if candidate.exists():
            existing.append(candidate.resolve())
        else:
            filters.append(arg)
    return existing, filters


def _tracked_source(path: Path, root: Path | None = None, include_tests: bool = False) -> bool:
    parts = path.parts
    if root is not None:
        try:
            parts = path.resolve().relative_to(root.resolve()).parts
        except ValueError:
            return False
    if not SKIP_DIRS.isdisjoint(parts) or not unreal_skip_dirs().isdisjoint(parts):
        return False
    if language_of(path) is None:
        return False
    return include_tests or not is_test_file(path)


def _changed_source(root: Path, include_tests: bool) -> list[Path]:
    return [path for path in _changed_files(root) if _tracked_source(path, root, include_tests)]


def _explicit_files(existing: list[Path], include_tests: bool) -> list[Path]:
    files: list[Path] = []
    for path in existing:
        if path.is_dir():
            files.extend(iter_source_files([path], include_tests))
        elif language_of(path) is not None:
            files.append(path)
    return files


def _selected(options: Options, root: Path, existing: list[Path]) -> list[Path]:
    tests = options.include_tests
    if options.changed:
        return _changed_source(root, tests)
    if options.source_roots:
        return iter_source_files([(root / path).resolve() for path in options.source_roots], tests)
    if existing:
        return _explicit_files(existing, tests)
    return iter_source_files([root], tests)


def _apply_filters(files: list[Path], filters: list[str]) -> list[Path]:
    if not filters:
        return files
    return [path for path in files if any(item in path.as_posix() for item in filters)]


def select_files(options: Options) -> list[Path]:
    root = options.project_root.resolve()
    existing, filters = _positionals(root, options.positionals)
    files = _apply_filters(_selected(options, root, existing), filters)
    return sorted({path.resolve() for path in files}, key=lambda path: path.as_posix())


def _check_config(files: list[Path]) -> str | None:
    """Load every `.ubmode/unreal.toml` the C++ files use, so a bad one stops the run first."""

    cpp = [path for path in files if language_of(path) == "cpp"]
    if not cpp:
        return None
    try:
        ubconfig = ensure_crapper().ubconfig
    except ImportError:
        return None  # the scan reports the skipped C++ files
    try:
        ubconfig.check_files(cpp)
    except ubconfig.ConfigError as exc:
        return str(exc)
    return None


def run(argv: list[str] | None = None) -> int:
    options = parse_args(argv)
    if options.action == "help":
        stream = sys.stdout if options.exit_code == 0 else sys.stderr
        print(options.message, file=stream, end="" if options.message.endswith("\n") else "\n")
        return options.exit_code
    if options.action == "format":
        print(options.message, file=sys.stderr, end="")
        return options.exit_code

    root = options.project_root.resolve()
    try:
        files = select_files(options)
    except GitStatusError as exc:
        print(exc.message, file=sys.stderr)
        return exc.code
    if not files:
        if options.changed:
            print(
                "--changed selected no source files, so no duplication scan ran. "
                "Test files count only with --include-tests.",
                file=sys.stderr,
            )
            return NOT_INSPECTED
        print("No source files to analyze.")
        return 0
    config_error = _check_config(files)
    if config_error:
        print(config_error, file=sys.stderr)
        return 1

    entries, warnings = scan_files(
        files, root, options.min_lines, options.min_nodes, options.jobs, options.members
    )
    for warning in warnings:
        print(f"dryer: {warning}", file=sys.stderr)
    candidates = find_duplicates(entries, options.threshold)
    metrics = write_metrics(candidates, root)
    if options.format == "edn":
        print(render_edn(candidates), end="")
    else:
        print(format_text(candidates), end="")
    print(f"Wrote {metrics}", file=sys.stderr)
    return 0


def _tolerate_console_encoding() -> None:
    """A Windows console is often cp1252. Replace what it cannot show instead of crashing."""

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def main(argv: list[str] | None = None) -> None:
    _tolerate_console_encoding()
    sys.exit(run(argv))
