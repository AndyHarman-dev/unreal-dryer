"""Every pair of sets whose Jaccard score reaches a threshold, without comparing all pairs.

Prefix filtering (the All-Pairs join of Bayardo, Ma and Srikant, 2007). Order
every token from rarest to most common. If J(A, B) >= t, then A and B share at
least ceil(t * |A|) tokens, so the first |A| - ceil(t * |A|) + 1 tokens of A
(its prefix) and the prefix of B share at least one. Only pairs whose
prefixes meet, and whose sizes are within the factor t (|B| >= t * |A|), are
scored. The scores are exact, so the result is the same as comparing every
pair, in the same orientation (the lower index first).

Rare tokens come first, so a prefix is mostly subtrees no other form has and
most forms meet few others. A threshold of 0 or below matches every pair,
disjoint ones included, so that case compares all pairs.
"""

from __future__ import annotations

import math
from collections import Counter

from dryer.shape import jaccard

_SLACK = 1e-9  # keep float rounding from shortening a prefix or a size bound


def _ranked(sets: list[frozenset[str]]) -> list[list[int]]:
    """Each set as token ranks, rarest first."""

    counts = Counter(token for tokens in sets for token in tokens)
    rank = {token: i for i, token in enumerate(sorted(counts, key=lambda t: (counts[t], t)))}
    return [sorted(rank[token] for token in tokens) for tokens in sets]


def _all_pairs(sets: list[frozenset[str]], threshold: float):
    for i, left in enumerate(sets):
        for j in range(i + 1, len(sets)):
            score = jaccard(left, sets[j])
            if score >= threshold:
                yield i, j, score


def _met(tokens: list[int], index: dict[int, list[int]], sizes, threshold: float, current: int) -> set[int]:
    """Indexed sets whose prefix meets this one's and that are large enough; then index this one."""

    prefix = len(tokens) - math.ceil(threshold * len(tokens) - _SLACK) + 1
    smallest = threshold * len(tokens) - _SLACK
    met: set[int] = set()
    for token in tokens[:prefix]:
        postings = index.setdefault(token, [])
        met.update(other for other in postings if sizes[other] >= smallest)
        postings.append(current)
    return met


def similar_pairs(sets: list[frozenset[str]], threshold: float):
    """(i, j, score) with i < j for every pair scoring at least `threshold`."""

    if threshold <= 0:
        yield from _all_pairs(sets, threshold)
        return
    ranked = _ranked(sets)
    sizes = [len(tokens) for tokens in sets]
    index: dict[int, list[int]] = {}
    # Smallest first: every set already indexed is no larger than the one probing.
    for current in sorted(range(len(sets)), key=lambda i: (sizes[i], i)):
        tokens = ranked[current]
        if not tokens:
            continue
        for other in _met(tokens, index, sizes, threshold, current):
            score = jaccard(sets[current], sets[other])
            if score >= threshold:
                yield min(current, other), max(current, other), score
