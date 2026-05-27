"""
Memory Blocks — Block file discovery.

Walks ``<project>/.memory/blocks/`` and optionally
``~/.memory-blocks/blocks/`` to discover ``.md`` block files.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List
from typing import Optional

from memory_blocks.models import DiscoveredBlock
from memory_blocks.parser import ParseError
from memory_blocks.parser import ValidationError
from memory_blocks.parser import parse_block

# --- Constants ---

PROJECT_BLOCKS_RELATIVE = Path(".memory") / "blocks"
GLOBAL_BLOCKS_DIR = Path.home() / ".memory-blocks" / "blocks"


# ---------------------------------------------------------------------------
# Path discovery
# ---------------------------------------------------------------------------


def detect_project_dir(start: Optional[Path] = None) -> Path:
    """
    Auto-detect the project directory.

    1. Start from *start* (or CWD).
    2. Walk up until finding ``.memory/blocks/`` or a ``.git`` directory.
    3. If neither found, default to *start* (or CWD).

    Args:
        start: Starting directory (defaults to :func:`Path.cwd`).

    Returns:
        The detected project root directory.
    """
    cwd = start or Path.cwd()
    for parent in [cwd] + list(cwd.parents):
        if (parent / PROJECT_BLOCKS_RELATIVE).is_dir():
            return parent
        if (parent / ".git").is_dir():
            return parent
    return cwd


def discover_block_files(
    project_dir: Optional[Path] = None,
    include_global: bool = False,
) -> List[Path]:
    """
    Discover all ``.md`` files from block directories.

    1. Walk ``<project_dir>/.memory/blocks/`` recursively for ``*.md``.
    2. If *include_global*, walk ``~/.memory-blocks/blocks/`` recursively.
    3. Return sorted list of unique file paths.

    Rules:
        - Only ``.md`` files are considered.
        - Files starting with ``.`` are skipped.
        - Directories are recursed into.
        - Files are sorted alphabetically for deterministic ordering.

    Args:
        project_dir: Project root (auto-detected if ``None``).
        include_global: Whether to include global blocks directory.

    Returns:
        Sorted list of ``.md`` file paths.
    """
    project_dir = project_dir or detect_project_dir()
    project_blocks = project_dir / PROJECT_BLOCKS_RELATIVE

    files: List[Path] = []

    if project_blocks.is_dir():
        for md_file in sorted(project_blocks.rglob("*.md")):
            if md_file.name.startswith("."):
                continue
            files.append(md_file)

    if include_global and GLOBAL_BLOCKS_DIR.is_dir():
        for md_file in sorted(GLOBAL_BLOCKS_DIR.rglob("*.md")):
            if md_file.name.startswith("."):
                continue
            files.append(md_file)

    return files


# ---------------------------------------------------------------------------
# Full discovery + parse pipeline
# ---------------------------------------------------------------------------


def discover(
    project_dir: Optional[Path] = None,
    include_global: bool = False,
    strict: bool = False,
) -> List[DiscoveredBlock]:
    """
    Discover and parse all block files.

    Project blocks take precedence over global blocks with the same
    ``id`` when duplicates are found.

    Args:
        project_dir: Project root (auto-detected if ``None``).
        include_global: Whether to include global blocks directory.
        strict: If ``True``, raise on parse/validation errors.
                Otherwise, print warnings to stderr and skip bad files.

    Returns:
        List of :class:`DiscoveredBlock` items, sorted by source_type
        (project first) then by id.
    """
    file_paths = discover_block_files(project_dir, include_global)
    blocks: List[DiscoveredBlock] = []

    # Classify as project vs global for sorting
    project_dir_resolved = (project_dir or detect_project_dir()).resolve()
    global_dir_resolved = GLOBAL_BLOCKS_DIR.resolve()

    for fp in file_paths:
        fp_resolved = fp.resolve()
        try:
            is_global = str(global_dir_resolved) in str(fp_resolved)
            source_type = "global" if is_global else "project"
        except Exception:
            source_type = "project"

        try:
            db = parse_block(fp, source_type=source_type)
            blocks.append(db)
        except (ParseError, ValidationError) as exc:
            if strict:
                raise
            print(f"Warning: skipping {fp}: {exc}", file=sys.stderr)
        except Exception as exc:
            if strict:
                raise
            print(f"Warning: skipping {fp}: {exc}", file=sys.stderr)

    # Deduplicate: project blocks take precedence over global with same id
    seen: dict[str, DiscoveredBlock] = {}
    for db in sorted(blocks, key=lambda b: (0 if b.source_type == "project" else 1, b.block.id)):
        if db.block.id not in seen or db.source_type == "project":
            seen[db.block.id] = db

    result = sorted(seen.values(), key=lambda b: (0 if b.source_type == "project" else 1, b.block.id))
    return result
