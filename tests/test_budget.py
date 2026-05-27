"""Tests for memory_blocks.budget — token budget selection."""

import pytest

from memory_blocks.budget import select_blocks
from memory_blocks.models import Block
from memory_blocks.models import DiscoveredBlock
from memory_blocks.models import MatchResult
from memory_blocks.models import Priority
from memory_blocks.models import ContextType
from memory_blocks.models import Triggers
from datetime import datetime


def _make_match_result(
    block_id: str = "test",
    total_score: float = 0.5,
    priority: Priority = Priority.MEDIUM,
    estimated_tokens: int = 100,
    source_type: str = "project",
) -> MatchResult:
    """Helper to create a MatchResult for testing."""
    block = Block(
        id=block_id,
        title=f"Test {block_id}",
        created=datetime(2025, 1, 1),
        updated=datetime(2025, 2, 1),
        estimated_tokens=estimated_tokens,
        priority=priority,
        triggers=Triggers(),
        context=ContextType.DEBUGGING,
    )
    db = DiscoveredBlock(
        block=block,
        source_path=f"/fake/{block_id}.md",
        body_markdown="Test body.",
        source_type=source_type,
    )
    return MatchResult(
        block=db,
        total_score=total_score,
    )


class TestSelectBlocks:
    """Tests for the token budget selection algorithm."""

    def test_empty_returns_empty(self):
        """Empty input should return empty list."""
        assert select_blocks([], 1000) == []

    def test_zero_cap_returns_empty(self):
        """Zero token cap should return empty list."""
        mr = _make_match_result(estimated_tokens=100)
        assert select_blocks([mr], 0) == []

    def test_all_fit_within_cap(self):
        """When all blocks fit, include all."""
        mrs = [
            _make_match_result("a", total_score=0.9, estimated_tokens=100),
            _make_match_result("b", total_score=0.5, estimated_tokens=200),
            _make_match_result("c", total_score=0.3, estimated_tokens=300),
        ]
        selected = select_blocks(mrs, 1000)
        assert len(selected) == 3
        # Should be sorted by score desc
        assert selected[0].block.block.id == "a"
        assert selected[1].block.block.id == "b"
        assert selected[2].block.block.id == "c"

    def test_partial_selection_knapsack(self):
        """When not all fit, knapsack should maximize score."""
        mrs = [
            _make_match_result("high-value", total_score=0.9, estimated_tokens=600),
            _make_match_result("low-value-1", total_score=0.4, estimated_tokens=300),
            _make_match_result("low-value-2", total_score=0.4, estimated_tokens=300),
        ]
        # Cap 600: can fit "high-value" (600) OR both lows (600)
        # high-value = 0.9, both lows = 0.8 → high-value wins
        selected = select_blocks(mrs, 600)
        assert len(selected) == 1
        assert selected[0].block.block.id == "high-value"

    def test_single_block_exceeds_cap(self):
        """A single block exceeding cap should be included with warning."""
        mr = _make_match_result("big-block", estimated_tokens=5000)
        selected = select_blocks([mr], 1000)
        assert len(selected) == 1
        assert selected[0].block.block.id == "big-block"

    def test_tiered_priority_selection(self):
        """Higher priority tiers should be preferred."""
        mrs = [
            _make_match_result("critical", total_score=0.5, priority=Priority.CRITICAL, estimated_tokens=400),
            _make_match_result("medium", total_score=0.9, priority=Priority.MEDIUM, estimated_tokens=400),
            _make_match_result("low", total_score=0.9, priority=Priority.LOW, estimated_tokens=400),
        ]
        # Cap 800: fits 2 blocks
        # Critical tier (priority 5) is processed first → "critical" included
        # Then next tier: both "medium" and "low" have priority < 5
        # "medium" (0.9, 400 tokens) vs "low" (0.9, 400 tokens)
        # Both have same score, so first one (medium) wins
        selected = select_blocks(mrs, 800)
        assert len(selected) == 2
        ids = {m.block.block.id for m in selected}
        assert "critical" in ids  # Highest priority tier

    def test_sort_by_score_desc(self):
        """Output should be sorted by total_score descending."""
        mrs = [
            _make_match_result("a", total_score=0.3, estimated_tokens=100),
            _make_match_result("b", total_score=0.9, estimated_tokens=100),
            _make_match_result("c", total_score=0.6, estimated_tokens=100),
        ]
        selected = select_blocks(mrs, 500)
        assert selected[0].total_score == 0.9
        assert selected[1].total_score == 0.6
        assert selected[2].total_score == 0.3

    def test_exact_fit(self):
        """Blocks that exactly fill the cap should be included."""
        mrs = [
            _make_match_result("a", total_score=0.8, estimated_tokens=500),
            _make_match_result("b", total_score=0.7, estimated_tokens=500),
        ]
        selected = select_blocks(mrs, 1000)
        assert len(selected) == 2

    def test_knapsack_prefers_score_over_fill(self):
        """Knapsack should prioritize total_score over filling the budget."""
        mrs = [
            _make_match_result("high-value", total_score=0.95, estimated_tokens=700),
            _make_match_result("filler-1", total_score=0.2, estimated_tokens=150),
            _make_match_result("filler-2", total_score=0.2, estimated_tokens=150),
        ]
        # Cap 700: can fit "high-value" (700, score=0.95) or fillers (300, score=0.4)
        # high-value wins
        selected = select_blocks(mrs, 700)
        assert len(selected) == 1
        assert selected[0].block.block.id == "high-value"
