"""The prefix join finds exactly the pairs that comparing every pair finds."""

import random
from pathlib import Path

import pytest

from dryer.scan import scan_files
from dryer.shape import jaccard
from dryer.similar import similar_pairs


def _brute(sets, threshold):
    return sorted(
        (i, j, jaccard(sets[i], sets[j]))
        for i in range(len(sets))
        for j in range(i + 1, len(sets))
        if jaccard(sets[i], sets[j]) >= threshold
    )


def _families(rng: random.Random, count: int):
    """Sets built as edits of a few shared bases, so many pairs score high."""

    bases = [frozenset(f"b{b}t{t}" for t in range(rng.randint(5, 60))) for b in range(6)]
    sets = []
    for _ in range(count):
        base = set(rng.choice(bases))
        for token in list(base):
            if rng.random() < 0.08:
                base.discard(token)
        base.update(f"x{rng.randint(0, 400)}" for _ in range(rng.randint(0, 4)))
        sets.append(frozenset(base))
    sets.append(frozenset())
    return sets


@pytest.mark.parametrize("seed", range(8))
@pytest.mark.parametrize("threshold", [0.82, 0.5, 0.95, 1.0, 0.0])
def test_the_join_matches_every_pair_compared(seed, threshold):
    sets = _families(random.Random(seed), 120)
    assert sorted(similar_pairs(sets, threshold)) == _brute(sets, threshold)


def test_identical_sets_score_one():
    a = frozenset({"x", "y", "z"})
    assert list(similar_pairs([a, frozenset({"q"}), a], 1.0)) == [(0, 2, 1.0)]


def test_worker_processes_return_the_same_entries_in_the_same_order(tmp_path):
    files = []
    for n in range(45):
        body = "\n".join(f"    total = combine(total, step{k}(xs, {n}))" for k in range(n % 5 + 2))
        path = tmp_path / f"m{n:02}.py"
        path.write_text(f"def f{n}(xs):\n    total = 0\n{body}\n    return total\n", encoding="utf-8")
        files.append(path)
    alone = scan_files(files, tmp_path, 1, 1, jobs=1)
    pooled = scan_files(files, tmp_path, 1, 1, jobs=3)
    assert pooled == alone
    assert [Path(e.file).name for e in pooled[0]] == [f"m{n:02}.py" for n in range(45)]
