"""Read source files and pair the forms that clear the similarity threshold.

With `jobs` above 1, files are read in that many worker processes. The
result is the same, in the same order, as reading them in this process.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

from dryer.discover import language_of
from dryer.extract import entries_in_source
from dryer.model import Duplicate, Entry, Span
from dryer.similar import similar_pairs

# Fewer files than this are read in-process: starting workers costs more.
_POOL_MIN_FILES = 40


def display_path(path: Path, root: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _keep(entry: Entry, min_lines: int, min_nodes: int) -> bool:
    lines = entry.end_line - entry.start_line + 1
    return lines >= min_lines and entry.nodes >= min_nodes


def scan_files(
    files: list[Path],
    root: Path,
    min_lines: int,
    min_nodes: int,
    jobs: int = 1,
    members: bool = False,
) -> tuple[list[Entry], list[str]]:
    if jobs > 1 and len(files) >= _POOL_MIN_FILES:
        chunks = _chunks(files, jobs * 4)
        work = partial(
            _scan_chunk, root=root, min_lines=min_lines, min_nodes=min_nodes, members=members
        )
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(work, chunks))
    else:
        results = [_scan_chunk(files, root, min_lines, min_nodes, members)]
    entries = [entry for found, _, _ in results for entry in found]
    warnings = [warning for _, found, _ in results for warning in found]
    skipped_cpp = sum(skipped for _, _, skipped in results)
    if skipped_cpp:
        warnings.append(
            f"skipped {skipped_cpp} C++ file(s): C++ needs crapper, installed or checked out "
            "next to dryer as crapper or unreal-crapper"
        )
    return entries, warnings


def _chunks(files: list[Path], count: int) -> list[list[Path]]:
    """`count` runs of consecutive files, so joining the results keeps the file order."""

    size = max(1, -(-len(files) // count))
    return [files[start : start + size] for start in range(0, len(files), size)]


def _scan_chunk(
    files: list[Path], root: Path, min_lines: int, min_nodes: int, members: bool = False
) -> tuple[list[Entry], list[str], int]:
    entries: list[Entry] = []
    warnings: list[str] = []
    skipped_cpp = 0
    for path in files:
        language = language_of(path)
        if language is None:
            continue
        source = path.read_text(encoding="utf-8", errors="replace")
        file = display_path(path, root)
        try:
            found, warning = entries_in_source(language, source, path.as_posix(), file, members)
        except ImportError:
            skipped_cpp += 1  # C++ needs crapper's reader
            continue
        if warning:
            warnings.append(f"{file}:{warning}")
        entries.extend(entry for entry in found if _keep(entry, min_lines, min_nodes))
    return entries, warnings, skipped_cpp


def _same_span(left: Entry, right: Entry) -> bool:
    if left.file != right.file:
        return False
    if left.start_line != right.start_line:
        return False
    return left.end_line == right.end_line


def _duplicate_key(item: Duplicate):
    score = -item.score
    return (
        score,
        item.language,
        item.left.file,
        item.left.start_line,
        item.right.file,
        item.right.start_line,
    )


def find_duplicates(entries: list[Entry], threshold: float) -> list[Duplicate]:
    """Pair forms of the same language. Each unordered pair is reported once."""

    by_language: dict[str, list[Entry]] = {}
    for entry in entries:
        by_language.setdefault(entry.language, []).append(entry)

    found: list[Duplicate] = []
    for language, group in by_language.items():
        sets = [entry.fingerprints for entry in group]
        for i, j, score in similar_pairs(sets, threshold):
            left, right = group[i], group[j]
            if _same_span(left, right):
                continue
            found.append(
                Duplicate(
                    score=score,
                    language=language,
                    left=Span(left.file, left.start_line, left.end_line),
                    right=Span(right.file, right.start_line, right.end_line),
                    left_nodes=left.nodes,
                    right_nodes=right.nodes,
                )
            )
    found.sort(key=_duplicate_key)
    return found
