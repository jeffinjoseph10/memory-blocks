"""
Memory Blocks — Condition-matching engine.

Computes relevance scores ``[0, 1]`` for each memory block against a
user-provided query consisting of a file path, error text, and keywords.
"""

from __future__ import annotations

from typing import Dict
from typing import List
from typing import Optional
from typing import Tuple

import re

from memory_blocks.models import Block
from memory_blocks.models import DiscoveredBlock
from memory_blocks.models import MatchResult
from memory_blocks.utils import tokenize

# Default scoring weights
DEFAULT_WEIGHTS: Tuple[float, float, float] = (0.25, 0.50, 0.25)
DEFAULT_THRESHOLD: float = 0.1

# How many characters of body text to include in keyword analysis
BODY_KEYWORD_MAX_CHARS = 500


def match_blocks(
    blocks: List[DiscoveredBlock],
    file_path: Optional[str] = None,
    error_text: Optional[str] = None,
    keywords: Optional[str] = None,
    weights: Tuple[float, float, float] = DEFAULT_WEIGHTS,
    threshold: float = DEFAULT_THRESHOLD,
) -> List[MatchResult]:
    """
    Score and rank memory blocks against the given query context.

    Args:
        blocks: List of discovered blocks to score.
        file_path: Current file path for file-pattern matching.
        error_text: Error message text for regex matching.
        keywords: Comma- or space-separated keyword string.
        weights: ``(file_weight, error_weight, keyword_weight)`` tuple.
        threshold: Minimum ``total_score`` to include a block in results.

    Returns:
        List of :class:`MatchResult` sorted by ``total_score`` descending,
        then priority descending, then fewest tokens first.
    """
    w_file, w_error, w_keyword = weights
    results: List[MatchResult] = []

    for db in blocks:
        fs = _compute_file_score(db.block, file_path)
        es = _compute_error_score(db.block, error_text)
        ks = _compute_keyword_score(db.block, db.body_markdown, keywords)

        total = w_file * fs + w_error * es + w_keyword * ks

        if total >= threshold:
            results.append(
                MatchResult(
                    block=db,
                    file_score=fs,
                    error_score=es,
                    keyword_score=ks,
                    total_score=total,
                )
            )

    # Sort: total_score desc → priority desc → fewest tokens first
    results.sort(
        key=lambda r: (
            r.total_score,
            r.block.block.priority,
            -r.block.block.estimated_tokens,
        ),
        reverse=True,
    )
    return results


# ---------------------------------------------------------------------------
# File Score  [0, 1]
# ---------------------------------------------------------------------------

def _compute_file_score(block: Block, file_path: Optional[str]) -> float:
    patterns = block.triggers.file_patterns

    # No user file path — neutral
    if not file_path:
        return 0.5

    # No patterns defined — broadly applicable
    if not patterns:
        return 0.3

    best = 0.0
    for pat in patterns:
        matched, specificity = _match_glob(file_path, pat)
        if matched and specificity > best:
            best = specificity

    return best


def _match_glob(file_path: str, pattern: str) -> Tuple[bool, float]:
    """
    Check whether *file_path* matches *pattern* using the ``pathspec``
    library and return ``(matched, specificity)``.

    *specificity* is the ratio of non-wildcard segments to total segments.
    """
    try:
        from pathspec import PathSpec
        from pathspec.patterns import GitWildMatchPattern

        spec = PathSpec.from_lines(GitWildMatchPattern, [pattern])
    except ImportError:
        # Fallback: simple fnmatch
        import fnmatch
        import os

        matched = fnmatch.fnmatch(os.path.basename(file_path), pattern)
        if matched:
            return True, 0.5
        return False, 0.0

    matched = spec.match_file(file_path)

    if not matched:
        return False, 0.0

    # Compute specificity: count non-wildcard segments / total segments
    segments = pattern.replace("\\", "/").split("/")
    if not segments:
        return True, 0.5

    non_wildcard = sum(
        1 for s in segments
        if s and "*" not in s and "?" not in s and "[" not in s
    )
    specificity = non_wildcard / len(segments) if segments else 0.5
    return True, max(specificity, 0.1)


# ---------------------------------------------------------------------------
# Error Score  [0, 1]
# ---------------------------------------------------------------------------

def _compute_error_score(block: Block, error_text: Optional[str]) -> float:
    patterns = block.triggers.error_patterns

    if not error_text:
        return 0.0

    if not patterns:
        return 0.0  # No error patterns defined — no error relevance

    best = 0.0
    error_length = len(error_text)
    if error_length == 0:
        return 0.0

    for pat in patterns:
        try:
            match = re.search(pat, error_text, re.IGNORECASE)
            if match:
                match_len = match.end() - match.start()
                score = match_len / error_length
                if score > best:
                    best = score
        except re.error:
            continue

    return best


# ---------------------------------------------------------------------------
# Keyword Score  [0, 1]  — Jaccard-like similarity
# ---------------------------------------------------------------------------

def _compute_keyword_score(
    block: Block,
    body_markdown: str,
    keywords: Optional[str],
) -> float:
    if not keywords:
        return 0.0

    user_kw = tokenize(keywords)
    if not user_kw:
        return 0.0

    # Build block keyword set
    block_kw = set(block.tags)
    block_kw |= set(block.triggers.keyword_patterns)
    block_kw |= tokenize(block.title)
    block_kw |= tokenize(body_markdown[:BODY_KEYWORD_MAX_CHARS])

    # Normalize: lowercase all
    block_kw = {k.lower() for k in block_kw}

    intersection = user_kw & block_kw
    union = user_kw | block_kw

    if not union:
        return 0.5  # Neutral

    return len(intersection) / len(union)
