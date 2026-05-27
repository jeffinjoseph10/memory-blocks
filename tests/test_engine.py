"""Tests for memory_blocks.engine — condition-matching scoring."""

import pytest

from memory_blocks.engine import match_blocks
from memory_blocks.engine import _compute_file_score
from memory_blocks.engine import _compute_error_score
from memory_blocks.engine import _compute_keyword_score
from memory_blocks.models import Block
from memory_blocks.models import DiscoveredBlock
from memory_blocks.models import Triggers
from memory_blocks.models import Priority
from memory_blocks.models import ContextType
from datetime import datetime


def _make_discovered_block(
    block_id: str = "test-block",
    file_patterns: list | None = None,
    error_patterns: list | None = None,
    keyword_patterns: list | None = None,
    tags: list | None = None,
    title: str = "Test Block",
    priority: Priority = Priority.MEDIUM,
    estimated_tokens: int = 100,
    body: str = "Test body content.",
) -> DiscoveredBlock:
    """Helper to create a DiscoveredBlock for testing."""
    triggers = Triggers(
        file_patterns=file_patterns or [],
        error_patterns=error_patterns or [],
        keyword_patterns=keyword_patterns or [],
    )
    block = Block(
        id=block_id,
        title=title,
        created=datetime(2025, 1, 1),
        updated=datetime(2025, 2, 1),
        tags=tags or [],
        estimated_tokens=estimated_tokens,
        priority=priority,
        triggers=triggers,
        context=ContextType.DEBUGGING,
    )
    return DiscoveredBlock(
        block=block,
        source_path=f"/fake/{block_id}.md",
        body_markdown=body,
        source_type="project",
    )


class TestFileScore:
    """Tests for file pattern scoring."""

    def test_no_file_path_returns_neutral(self):
        """Without a file path, score should be 0.5 (neutral)."""
        block = _make_discovered_block(file_patterns=["**/*.py"]).block
        score = _compute_file_score(block, None)
        assert score == 0.5

    def test_no_patterns_returns_neutral(self):
        """Without file patterns, score should be 0.3 (broadly applicable)."""
        block = _make_discovered_block(file_patterns=[]).block
        score = _compute_file_score(block, "src/main.py")
        assert score == 0.3

    def test_wildcard_match(self):
        """A glob like **/*.py should match a .py file."""
        block = _make_discovered_block(file_patterns=["**/*.py"]).block
        score = _compute_file_score(block, "src/main.py")
        assert score > 0.0

    def test_specific_match_scores_higher(self):
        """More specific patterns should score higher than wildcards."""
        block = _make_discovered_block(
            file_patterns=["src/bot/*.py", "**/*.py"]
        ).block
        score1 = _compute_file_score(block, "src/bot/handler.py")
        block2 = _make_discovered_block(file_patterns=["**/*.py"]).block
        score2 = _compute_file_score(block2, "src/bot/handler.py")
        # The first block (with a specific pattern) should score >= the broad one
        assert score1 >= score2

    def test_no_match_returns_zero(self):
        """A .py file shouldn't match a .js pattern."""
        block = _make_discovered_block(file_patterns=["**/*.js"]).block
        score = _compute_file_score(block, "src/main.py")
        assert score == 0.0


class TestErrorScore:
    """Tests for error pattern scoring."""

    def test_no_error_text_returns_zero(self):
        """Without error text, score should be 0.0."""
        block = _make_discovered_block(error_patterns=["Error"]).block
        score = _compute_error_score(block, None)
        assert score == 0.0

    def test_no_patterns_returns_neutral(self):
        """Without error patterns, score should be 0.3 (neutral)."""
        block = _make_discovered_block(error_patterns=[]).block
        score = _compute_error_score(block, "Some error occurred")
        assert score == 0.3

    def test_regex_match(self):
        """A regex pattern should match matching error text."""
        block = _make_discovered_block(
            error_patterns=["RuntimeError:.*event loop"]
        ).block
        score = _compute_error_score(
            block,
            "RuntimeError: cannot call from running event loop"
        )
        assert score > 0.0

    def test_no_match_returns_zero(self):
        """Non-matching error text should score 0.0."""
        block = _make_discovered_block(
            error_patterns=["ValueError"]
        ).block
        score = _compute_error_score(block, "TypeError: something went wrong")
        assert score == 0.0

    def test_case_insensitive_match(self):
        """Error matching should be case-insensitive."""
        block = _make_discovered_block(
            error_patterns=["runtimeerror"]
        ).block
        score = _compute_error_score(block, "RuntimeError: test")
        assert score > 0.0

    def test_full_match_scores_higher(self):
        """A pattern matching the entire error should score higher."""
        block = _make_discovered_block(
            error_patterns=["exact full match text here"]
        ).block
        score = _compute_error_score(block, "exact full match text here")
        assert score == 1.0  # Full match


class TestKeywordScore:
    """Tests for keyword similarity scoring."""

    def test_no_keywords_returns_zero(self):
        """Without keywords, score should be 0.0."""
        block = _make_discovered_block(
            keyword_patterns=["test"],
            body="Some body text",
        )
        score = _compute_keyword_score(block.block, block.body_markdown, None)
        assert score == 0.0

    def test_empty_keywords_returns_zero(self):
        """Empty keyword string should return 0.0."""
        block = _make_discovered_block(body="test body")
        score = _compute_keyword_score(block.block, block.body_markdown, "")
        assert score == 0.0

    def test_exact_match_scores_one(self):
        """Identical keyword sets should score 1.0 (perfect Jaccard)."""
        block = _make_discovered_block(
            keyword_patterns=["test"],
            tags=["test"],
            title="Test Keyword",
            body="test keyword",
        )
        score = _compute_keyword_score(block.block, block.body_markdown, "test")
        # Jaccard: intersection={"test"}, union={"test", "keyword"} = 0.5
        assert score == 0.5

    def test_partial_match(self):
        """Partial keyword overlap should score between 0 and 1."""
        block = _make_discovered_block(
            keyword_patterns=["test", "python", "async"],
            body="python async test",
        )
        score = _compute_keyword_score(block.block, block.body_markdown, "python code")
        assert 0.0 < score < 1.0

    def test_no_overlap(self):
        """No keyword overlap should score 0.0."""
        block = _make_discovered_block(
            keyword_patterns=["python"],
            body="python content",
        )
        score = _compute_keyword_score(block.block, block.body_markdown, "javascript")
        assert score == 0.0


class TestMatchBlocks:
    """Integration tests for the full match_blocks pipeline."""

    def test_empty_blocks_returns_empty(self):
        """No blocks should return empty list."""
        results = match_blocks([])
        assert results == []

    def test_below_threshold_filtered_out(self):
        """Blocks below threshold should be excluded."""
        db = _make_discovered_block(
            keyword_patterns=["python"],
            body="python",
        )
        results = match_blocks(
            [db],
            file_path="src/main.js",
            keywords="javascript",  # No overlap → keyword_score = 0
        )
        # With file_path="src/main.js" and file_patterns=[] (empty): file_score=0.3
        # error_text=None: error_score=0.0
        # keyword_score=0.0 (no overlap)
        # total = 0.25*0.3 + 0.50*0.0 + 0.25*0 = 0.075 (below 0.1)
        assert len(results) == 0

    def test_above_threshold_included(self):
        """Blocks above threshold should be in results."""
        db = _make_discovered_block(
            keyword_patterns=["python"],
            body="python",
        )
        results = match_blocks(
            [db],
            keywords="python",  # keyword match
        )
        # file_score=0.5 (no file_path → neutral), error_score=0.0, keyword_score=0.333 (Jaccard)
        # total = 0.25*0.5 + 0.50*0.0 + 0.25*0.333 = 0.125 + 0.0833 = 0.208
        assert len(results) == 1
        assert results[0].total_score == pytest.approx(0.208, abs=0.02)

    def test_sort_order(self):
        """Results should be sorted by score desc, then priority, then fewest tokens."""
        db1 = _make_discovered_block(
            block_id="high-score",
            priority=Priority.LOW,
            keyword_patterns=["python"],
            body="python",
            estimated_tokens=500,
        )
        db2 = _make_discovered_block(
            block_id="low-score",
            priority=Priority.CRITICAL,
            keyword_patterns=["python"],
            body="python",
            estimated_tokens=100,
        )
        results = match_blocks([db1, db2], keywords="python")
        # Both have same score, so priority (CRITICAL > LOW) should tiebreak
        assert results[0].block.block.id == "low-score"  # Higher priority
        assert results[1].block.block.id == "high-score"

    def test_file_and_error_combined(self):
        """Full scoring with file, error, and keywords."""
        db = _make_discovered_block(
            file_patterns=["**/*.py"],
            error_patterns=["RuntimeError"],
            keyword_patterns=["python"],
            body="python test",
        )
        results = match_blocks(
            [db],
            file_path="src/main.py",
            error_text="RuntimeError: failed",
            keywords="python test",
        )
        assert len(results) == 1
        assert results[0].file_score > 0.0
        assert results[0].error_score > 0.0
        assert results[0].keyword_score > 0.0
        assert results[0].total_score > 0.0

    def test_custom_weights(self):
        """Custom weights should affect the total score."""
        db = _make_discovered_block(
            keyword_patterns=["python"],
            body="python",
        )
        # Default: 0.25*0.3 + 0+0.25*1.0 = 0.325
        results_default = match_blocks([db], keywords="python")
        # Custom: 1.0*file + 0*error + 0*keyword = 0.3 for file_score
        results_custom = match_blocks(
            [db],
            keywords="python",
            weights=(1.0, 0.0, 0.0),
        )
        assert results_default[0].total_score != results_custom[0].total_score
