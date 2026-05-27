"""Tests for memory_blocks.parser — YAML frontmatter parsing."""

import pytest

from memory_blocks.parser import parse_block
from memory_blocks.parser import parse_block_raw
from memory_blocks.parser import ParseError
from memory_blocks.parser import ValidationError
from memory_blocks.models import DiscoveredBlock
from memory_blocks.models import ContextType
from memory_blocks.models import Priority


class TestParseBlock:
    """Tests for parsing .md files into DiscoveredBlock."""

    def test_parse_valid_block(self, valid_block_path):
        """A valid block file should parse without errors."""
        db = parse_block(valid_block_path, source_type="project")
        assert isinstance(db, DiscoveredBlock)
        assert db.block.id == "valid-block"
        assert db.block.title == "Valid Test Block"
        assert db.block.priority == Priority.MEDIUM  # 2
        assert db.block.context == ContextType.DEBUGGING
        assert "test" in db.block.tags
        assert "python" in db.block.tags
        assert db.block.estimated_tokens > 0
        assert db.source_type == "project"
        assert len(db.body_markdown) > 0

    def test_parse_invalid_frontmatter(self, invalid_frontmatter_path):
        """A file without YAML frontmatter should raise ParseError."""
        with pytest.raises(ParseError, match="valid YAML frontmatter"):
            parse_block(invalid_frontmatter_path)

    def test_parse_raw_valid(self, sample_block_content):
        """Parse a raw string with valid frontmatter."""
        db = parse_block_raw(sample_block_content, source_type="test")
        assert db.block.id == "sample-block"
        assert db.block.title == "Sample Block"
        assert db.block.priority == Priority.HIGH  # 3
        assert db.source_type == "test"

    def test_parse_raw_empty_frontmatter(self):
        """Empty frontmatter should raise ParseError."""
        with pytest.raises(ParseError):
            parse_block_raw("---\n---\nBody")

    def test_parse_raw_missing_required_fields(self):
        """Missing required fields should raise ValidationError."""
        content = """---
id: test-id
title: Test
created: 2025-01-01T00:00:00+00:00
updated: 2025-01-01T00:00:00+00:00
# Missing estimated_tokens
---
Body
"""
        # This should still work because estimated_tokens gets auto-populated
        db = parse_block_raw(content)
        assert db.block.estimated_tokens > 0

    def test_parse_raw_invalid_id_pattern(self):
        """An id that doesn't match the slug pattern should fail."""
        content = """---
id: INVALID-ID
title: Test
created: 2025-01-01T00:00:00+00:00
updated: 2025-01-01T00:00:00+00:00
estimated_tokens: 100
---
Body
"""
        with pytest.raises(ValidationError):
            parse_block_raw(content)

    def test_auto_estimate_tokens(self):
        """When estimated_tokens is 0, it should be auto-calculated."""
        content = """---
id: test-auto
title: Auto Token Test
created: 2025-01-01T00:00:00+00:00
updated: 2025-01-01T00:00:00+00:00
estimated_tokens: 0
---
This is a test body with some content to estimate tokens for.
"""
        db = parse_block_raw(content)
        assert db.block.estimated_tokens > 0
        assert db.block.estimated_tokens >= 1

    def test_updated_before_created_raises(self):
        """updated < created should fail validation."""
        content = """---
id: bad-dates
title: Bad Dates
created: 2025-06-01T00:00:00+00:00
updated: 2025-01-01T00:00:00+00:00
estimated_tokens: 100
---
Body
"""
        with pytest.raises(ValidationError, match="updated must be >= created"):
            parse_block_raw(content)

    def test_multi_trigger_block(self, multi_trigger_block_path):
        """A block with multiple triggers should parse correctly."""
        db = parse_block(multi_trigger_block_path)
        assert db.block.id == "multi-trigger-block"
        assert len(db.block.triggers.file_patterns) == 2
        assert len(db.block.triggers.error_patterns) == 2
        assert len(db.block.triggers.keyword_patterns) == 5
        assert db.block.priority == Priority.VERY_HIGH
        assert db.block.context == ContextType.KNOWN_BUG
