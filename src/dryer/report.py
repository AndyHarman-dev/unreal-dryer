"""Text and EDN reports. The text layout matches dry4clj."""

from __future__ import annotations

import contextlib
import os
import tempfile
import time
from pathlib import Path

from dryer.model import Duplicate


def format_text(candidates: list[Duplicate]) -> str:
    if not candidates:
        return "No duplicate candidates found.\n"
    blocks = []
    for candidate in candidates:
        left = candidate.left
        right = candidate.right
        blocks.append(
            f"DUPLICATE score={candidate.score:.2f}\n"
            f"  {left.file}:{left.start_line}-{left.end_line}\n"
            f"  {right.file}:{right.start_line}-{right.end_line}"
        )
    return "\n\n".join(blocks) + "\n"


def _edn_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _edn_float(value: float) -> str:
    text = f"{value:.12f}".rstrip("0").rstrip(".")
    if "." not in text:
        text += ".0"
    return text


def _span_edn(span) -> str:
    return (
        f"{{:file {_edn_string(span.file)}, "
        f":start-line {span.start_line}, :end-line {span.end_line}}}"
    )


def _candidate_edn(candidate: Duplicate) -> str:
    return "\n".join(
        [
            f" {{:score {_edn_float(candidate.score)}",
            f"  :language {_edn_string(candidate.language)}",
            f"  :left {_span_edn(candidate.left)}",
            f"  :right {_span_edn(candidate.right)}",
            f"  :left-nodes {candidate.left_nodes}",
            f"  :right-nodes {candidate.right_nodes}}}",
        ]
    )


def render_edn(candidates: list[Duplicate]) -> str:
    """EDN map `{:candidates [...]}` with dry4clj's keys, plus `:language`."""

    if not candidates:
        return "{:candidates []}\n"
    rows = [_candidate_edn(candidate) for candidate in candidates]
    return "{:candidates [\n" + "\n".join(rows) + "\n]}\n"


def metrics_path(root: Path) -> Path:
    return root / ".metrics" / "dry.edn"


def write_metrics(candidates: list[Duplicate], root: Path) -> Path:
    """Write beside the target and rename over it, so a reader never sees half a file.

    dryer does not need crapper on a git tree, so this is not crapper's helper.
    """

    path = metrics_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".dry.edn.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(render_edn(candidates))
        _replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    return path


def _replace(source: str, target: Path, tries: int = 50) -> None:
    """On Windows a reader holding the file open blocks the rename for a moment."""

    for attempt in range(tries):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.1)
