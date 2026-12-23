"""--changed in a Perforce tree lists the files Perforce has open."""

import pytest

from dryer.cli import GitStatusError, _changed_files, run
from dryer.crapper_link import ensure_crapper


def test_a_perforce_tree_uses_p4_opened_files(tmp_path, monkeypatch):
    vcs = ensure_crapper().vcs
    opened = tmp_path / "Source" / "Thing.cpp"
    monkeypatch.setenv("UBMODE_VCS", "p4")
    monkeypatch.setattr(vcs, "p4_changed_files", lambda root: [opened])
    assert _changed_files(tmp_path) == [opened]


def test_changed_with_no_opened_source_is_not_a_clean_scan(tmp_path, monkeypatch, capsys):
    vcs = ensure_crapper().vcs
    monkeypatch.setenv("UBMODE_VCS", "p4")
    monkeypatch.setattr(vcs, "p4_changed_files", lambda root: [])

    assert run(["--root", str(tmp_path), "--changed"]) == 4
    captured = capsys.readouterr()
    assert "no duplication scan ran" in captured.err
    assert "--include-tests" in captured.err
    assert not (tmp_path / ".metrics/dry.edn").exists()


def test_a_p4_failure_keeps_the_tools_error_type(tmp_path, monkeypatch):
    vcs = ensure_crapper().vcs
    monkeypatch.setenv("UBMODE_VCS", "p4")

    def fail(root):
        raise vcs.P4Error(1, "Connect to server failed")

    monkeypatch.setattr(vcs, "p4_changed_files", fail)
    with pytest.raises(GitStatusError, match="Connect to server failed") as failed:
        _changed_files(tmp_path)
    assert failed.value.code == 1


def test_a_git_repo_below_a_perforce_config_uses_git(tmp_path, monkeypatch):
    import subprocess

    vcs = ensure_crapper().vcs
    monkeypatch.delenv("UBMODE_VCS", raising=False)
    monkeypatch.delenv("P4CONFIG", raising=False)
    (tmp_path / "p4config.txt").write_text("P4CLIENT=workspace\n", encoding="utf-8")
    repo = tmp_path / "Game"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")

    def unexpected(root):
        raise AssertionError("the nearer .git should win over the p4config.txt above it")

    monkeypatch.setattr(vcs, "p4_changed_files", unexpected)
    assert _changed_files(repo) == [(repo / "a.py").resolve()]


def test_git_changed_files_work_without_crapper(tmp_path, monkeypatch):
    import subprocess

    import dryer.cli as cli

    def missing():
        raise ImportError("crapper is not installed")

    monkeypatch.setattr(cli, "ensure_crapper", missing)
    monkeypatch.delenv("UBMODE_VCS", raising=False)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert _changed_files(tmp_path) == [(tmp_path / "a.py").resolve()]


def test_a_forced_p4_tree_without_crapper_is_a_clear_error(tmp_path, monkeypatch):
    import dryer.cli as cli

    def missing():
        raise ImportError("crapper is not installed")

    monkeypatch.setattr(cli, "ensure_crapper", missing)
    monkeypatch.setenv("UBMODE_VCS", "p4")
    with pytest.raises(GitStatusError, match="crapper") as failed:
        _changed_files(tmp_path)
    assert failed.value.code == 1
