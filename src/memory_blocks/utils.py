"""
Memory Blocks — Utility helpers.

Provides token estimation, string tokenization for keyword matching,
and path resolution utilities.
"""

import math
import re
from typing import List
from typing import Set


# Approximate token-to-character ratio for English text.
# GPT-family tokenizers average ~4 chars per token for English.
CHARS_PER_TOKEN = 4.0


def estimate_tokens(text: str) -> int:
    """
    Estimate the number of tokens in *text* using a character-count heuristic.

    Returns at least 1 for any non-empty string.
    """
    if not text:
        return 0
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def tokenize(text: str) -> Set[str]:
    """
    Split *text* into a set of normalized keyword tokens.

    - Lowercases
    - Splits on non-alphanumeric boundaries
    - Drops tokens shorter than 2 characters
    """
    if not text:
        return set()
    raw = re.split(r"[^a-zA-Z0-9]+", text.lower())
    return {t for t in raw if len(t) >= 2}


# Common English stopwords filtered during tokenization (optional use).
_STOPWORDS: Set[str] = {
    "the", "and", "for", "are", "but", "not", "you", "all", "can",
    "had", "her", "was", "one", "our", "out", "has", "have", "from",
    "they", "that", "this", "with", "will", "been", "when", "make",
    "like", "just", "into", "over", "some", "such", "than", "then",
    "them", "very", "what", "when", "which", "who", "how", "about",
    "each", "said", "does", "your", "more", "also", "its",
}


def tokenize_no_stopwords(text: str) -> Set[str]:
    """Tokenize and remove common English stopwords."""
    return tokenize(text) - _STOPWORDS


def resolve_path(path_str: str) -> str:
    """
    Resolve a path string to an absolute path, expanding ``~`` and
    normalizing separators.
    """
    import os
    return os.path.abspath(os.path.expanduser(path_str))
