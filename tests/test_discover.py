"""Tests for memory_blocks.discover — block file discovery."""

import os
import tempfile
from pathlib import Path

import pytest

from memory_blocks.discover import (
    discover,
    discover_block_files,
    detect_project_dir,
    PROJECT_BLOCKS_RELATIVE,
)


class TestDetectProjectDir:
    """Tests for auto-detection of the project directory."""

    def test_detect_from_blocks_dir(self, tmp_path):
        """Should detect a project dir that has .memory/blocks/."""
        blocks_dir = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks_dir.mkdir(parents=True)
        detected = detect_project_dir(start=tmp_path)
        assert detected == tmp_path

    def test_detect_from_git_dir(self, tmp_path):
        """Should detect a project dir that has .git/."""
        git_dir = tmp_path / ".git"
        git_dir.mkdir()
        detected = detect_project_dir(start=tmp_path)
        assert detected == tmp_path

    def test_detect_fallback_to_cwd(self, tmp_path):
        """Should fall back to start directory if nothing found."""
        detected = detect_project_dir(start=tmp_path)
        assert detected == tmp_path

    def test_walk_up_to_find_blocks(self, tmp_path):
        """Should walk up from subdirectory to find .memory/blocks/."""
        blocks_dir = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks_dir.mkdir(parents=True)
        subdir = tmp_path / "src" / "module"
        subdir.mkdir(parents=True)
        detected = detect_project_dir(start=subdir)
        assert detected == tmp_path


class TestDiscoverBlockFiles:
    """Tests for file discovery from block directories."""

    def test_empty_directory(self, tmp_path):
        """Empty blocks directory returns empty list."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        files = discover_block_files(project_dir=tmp_path)
        assert files == []

    def test_finds_md_files(self, tmp_path):
        """Should find .md files in the blocks directory."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        (blocks / "test-block.md").write_text("---\nid: test\n---\nTest")
        (blocks / "another.md").write_text("---\nid: another\n---\nAnother")
        files = discover_block_files(project_dir=tmp_path)
        assert len(files) == 2

    def test_skips_non_md_files(self, tmp_path):
        """Should only include .md files."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        (blocks / "test-block.md").write_text("---\nid: test\n---\nTest")
        (blocks / "notes.txt").write_text("Just notes")
        (blocks / "config.yaml").write_text("key: value")
        files = discover_block_files(project_dir=tmp_path)
        assert len(files) == 1
        assert files[0].name == "test-block.md"

    def test_skips_hidden_files(self, tmp_path):
        """Files starting with '.' should be skipped."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        (blocks / ".hidden.md").write_text("---\nid: hidden\n---\nHidden")
        (blocks / "visible.md").write_text("---\nid: visible\n---\nVisible")
        files = discover_block_files(project_dir=tmp_path)
        assert len(files) == 1
        assert files[0].name == "visible.md"

    def test_recursive_discovery(self, tmp_path):
        """Should recursively find .md files in subdirectories."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        subdir = blocks / "python"
        subdir.mkdir(parents=True)
        (blocks / "root-block.md").write_text("---\nid: root\n---\nRoot")
        (subdir / "nested-block.md").write_text("---\nid: nested\n---\nNested")
        files = discover_block_files(project_dir=tmp_path)
        assert len(files) == 2

    def test_no_blocks_dir_returns_empty(self, tmp_path):
        """If .memory/blocks/ doesn't exist, return empty list."""
        files = discover_block_files(project_dir=tmp_path)
        assert files == []


class TestDiscover:
    """Tests for the full discover + parse pipeline."""

    def test_parse_valid_blocks(self, tmp_path):
        """Valid block files should be parsed and returned."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        (blocks / "block-a.md").write_text("""\
---
id: block-a
title: Block A
created: 2025-01-01T00:00:00+00:00
updated: 2025-02-01T00:00:00+00:00
estimated_tokens: 100
priority: 3
context: debugging
---
# Block A

Content for block A.
""")
        (blocks / "block-b.md").write_text("""\
---
id: block-b
title: Block B
created: 2025-01-01T00:00:00+00:00
updated: 2025-02-01T00:00:00+00:00
estimated_tokens: 200
priority: 2
context: architecture
---
# Block B

Content for block B.
""")
        results = discover(project_dir=tmp_path)
        assert len(results) == 2
        ids = {r.block.id for r in results}
        assert ids == {"block-a", "block-b"}

    def test_skip_invalid_blocks_non_strict(self, tmp_path):
        """Invalid blocks should be skipped (not raise) in non-strict mode."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        (blocks / "valid.md").write_text("""\
---
id: valid
title: Valid
created: 2025-01-01T00:00:00+00:00
updated: 2025-02-01T00:00:00+00:00
estimated_tokens: 100
---
# Valid
""")
        (blocks / "invalid.md").write_text("No frontmatter here.")
        results = discover(project_dir=tmp_path, strict=False)
        assert len(results) == 1
        assert results[0].block.id == "valid"

    def test_raise_on_invalid_strict(self, tmp_path):
        """Invalid blocks should raise in strict mode."""
        blocks = tmp_path / PROJECT_BLOCKS_RELATIVE
        blocks.mkdir(parents=True)
        (blocks / "invalid.md").write_text("No frontmatter.")
        with pytest.raises(Exception):
            discover(project_dir=tmp_path, strict=True)

    def test_project_override_global(self, tmp_path):
        """Project block with same id as global should take precedence."""
        project_dir = tmp_path / "project"
        project_blocks = project_dir / PROJECT_BLOCKS_RELATIVE
        project_blocks.mkdir(parents=True)

        (project_blocks / "dup.md").write_text("""\
---
id: duplicate
title: Project Version
created: 2025-01-01T00:00:00+00:00
updated: 2025-02-01T00:00:00+00:00
estimated_tokens: 100
---
# Project
""")

        results = discover(project_dir=project_dir, include_global=False)
        assert len(results) == 1
        assert results[0].block.title == "Project Version"
        assert results[0].source_type == "project"
