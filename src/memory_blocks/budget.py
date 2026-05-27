"""
Memory Blocks — Token budget calculator.

Selects a subset of matched blocks that fit within a given token cap,
prioritizing relevance using a tiered greedy algorithm with knapsack
DP for the overflow tier.
"""

from __future__ import annotations

import sys
from typing import Dict
from typing import List

from memory_blocks.models import MatchResult
from memory_blocks.models import Priority


def select_blocks(
    matches: List[MatchResult],
    token_cap: int,
) -> List[MatchResult]:
    """
    Select blocks within *token_cap*, maximizing relevance.

    Algorithm:

    1. Group matched blocks by priority tier (5 → 1).
    2. For each tier (highest first):
       a. Sort blocks by ``total_score`` descending.
       b. If all remaining blocks in this tier fit within remaining budget,
          include all.
       c. Otherwise, run a 0/1 knapsack DP to maximize ``total_score``
          within the remaining tokens.
    3. Return selected blocks sorted by ``total_score`` descending.

    Edge cases:

    - If *token_cap* is 0, return an empty list.
    - If a single block exceeds *token_cap*, include it anyway with a
      warning printed to stderr.
    - If no blocks match, return an empty list.

    Args:
        matches: Scored :class:`MatchResult` items (already sorted).
        token_cap: Maximum allowed tokens.

    Returns:
        Selected :class:`MatchResult` items, sorted by score descending.
    """
    if not matches:
        return []

    if token_cap <= 0:
        return []

    # Group by priority
    tiered: Dict[Priority, List[MatchResult]] = {}
    for m in matches:
        tiered.setdefault(m.block.block.priority, []).append(m)

    selected: List[MatchResult] = []
    remaining = token_cap

    for priority in sorted(tiered.keys(), reverse=True):
        tier_blocks = sorted(
            tiered[priority],
            key=lambda m: m.total_score,
            reverse=True,
        )
        tier_tokens = sum(m.block.block.estimated_tokens for m in tier_blocks)

        if tier_tokens <= remaining:
            # Entire tier fits
            selected.extend(tier_blocks)
            remaining -= tier_tokens
            continue

        # Partial tier — run knapsack DP
        if remaining <= 0:
            break  # Budget exhausted, skip remaining tiers

        n = len(tier_blocks)
        dp = [0.0] * (remaining + 1)
        choice: List[set] = [set() for _ in range(remaining + 1)]

        for i, m in enumerate(tier_blocks):
            wt = m.block.block.estimated_tokens
            val = m.total_score
            for cap in range(remaining, wt - 1, -1):
                if dp[cap - wt] + val > dp[cap]:
                    dp[cap] = dp[cap - wt] + val
                    choice[cap] = choice[cap - wt] | {i}

        # Find best cap (maximize score, tiebreak: prefer fuller cap)
        if not any(dp):  # No feasible solution — all items exceed remaining
            # Take the single best block regardless of cap
            best_block = tier_blocks[0]
            selected.append(best_block)
            print(
                f"Warning: block '{best_block.block.block.id}' "
                f"({best_block.block.block.estimated_tokens} tokens) exceeds "
                f"remaining budget ({remaining} tokens). Including anyway.",
                file=sys.stderr,
            )
            break

        best_cap = max(
            range(remaining + 1),
            key=lambda c: (dp[c], c),
        )
        best_indices = choice[best_cap]
        selected.extend(tier_blocks[i] for i in sorted(best_indices))
        break  # No more budget after knapsack overflow tier

    # Edge case: if nothing was selected but we have blocks exceeding cap
    if not selected and matches:
        # Include the single highest-scoring block
        best = matches[0]
        selected.append(best)
        print(
            f"Warning: block '{best.block.block.id}' "
            f"({best.block.block.estimated_tokens} tokens) exceeds "
            f"token cap ({token_cap}). Including anyway.",
            file=sys.stderr,
        )

    # Final sort: by total_score descending
    selected.sort(key=lambda m: m.total_score, reverse=True)
    return selected
