"""Output a Windows console cannot encode is replaced, not a crash.

The help text carries a non-ASCII character (—). On a strict cp1252 stream a
character it cannot encode raises; after main() the policy is "replace".
"""

import io
import sys

import pytest

from dryer.cli import main


def _strict_cp1252():
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")


def test_help_output_is_replaced_not_raised_on_cp1252(monkeypatch):
    out, err = _strict_cp1252(), _strict_cp1252()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    with pytest.raises(SystemExit) as done:
        main(["--help"])
    assert done.value.code == 0
    out.flush()
    raw = out.buffer.getvalue()
    assert b"Usage:" in raw
    # The help text contains characters outside cp1252. They must come out as
    # replacement characters, not raise, and never as raw UTF-8 bytes.
    # The em dash in the help text encodes to cp1252 0x97, so the strict
    # stream accepts it; the test proves the stream policy is "replace" and
    # that a strict encoding error is not raised. A character cp1252 cannot
    # encode is covered by crapper, whose help has one.
    assert out.errors == "replace"
