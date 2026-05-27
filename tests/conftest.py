"""Shared pytest fixtures for Memory Blocks tests."""

from pathlib import Path
import pytest


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to the test fixtures directory."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def valid_block_path(fixtures_dir: Path) -> Path:
    return fixtures_dir / "valid-block.md"


@pytest.fixture
def multi_trigger_block_path(fixtures_dir: Path) -> Path:
    return fixtures_dir / "multi-trigger-block.md"


@pytest.fixture
def invalid_frontmatter_path(fixtures_dir: Path) -> Path:
    return fixtures_dir / "invalid-frontmatter.md"


@pytest.fixture
def sample_block_yaml() -> str:
    return """\
id: sample-block
title: Sample Block
created: 2025-01-01T00:00:00+00:00
updated: 2025-02-01T00:00:00+00:00
tags:
  - test
estimated_tokens: 100
priority: 3
triggers:
  file_patterns:
    - "**/*.py"
  error_patterns:
    - "error.*sample"
  keyword_patterns:
    - sample
    - test
context: debugging\
"""


@pytest.fixture
def sample_block_content(sample_block_yaml: str) -> str:
    return f"---\n{sample_block_yaml}\n---\n# Sample Block\n\nTest content."
