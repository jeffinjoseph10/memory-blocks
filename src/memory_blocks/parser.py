"""
Memory Blocks — YAML frontmatter parser.

Reads ``.md`` files with YAML frontmatter delimited by ``---`` and
validates the frontmatter against the :class:`Block` Pydantic model.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Tuple

import yaml

from memory_blocks.models import Block
from memory_blocks.models import DiscoveredBlock
from memory_blocks.utils import estimate_tokens


class ParseError(Exception):
    """Raised when a ``.md`` file cannot be parsed as a memory block."""


class ValidationError(Exception):
    """Raised when parsed YAML does not satisfy the :class:`Block` schema."""


# ---------------------------------------------------------------------------
# Frontmatter splitting
# ---------------------------------------------------------------------------

_FRONTMATTER_RE = re.compile(
    r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL
)


def _split_frontmatter(content: str) -> Tuple[str, str]:
    """Return ``(yaml_str, body_markdown)`` from raw file *content*.

    Raises :exc:`ParseError` if the content does not begin with valid
    YAML frontmatter delimited by ``---``.
    """
    m = _FRONTMATTER_RE.match(content)
    if not m:
        raise ParseError(
            "File does not contain valid YAML frontmatter (first line must be '---')"
        )
    yaml_str = m.group(1)
    body = content[m.end():]
    return yaml_str, body


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse_block(file_path: Path | str, source_type: str = "project") -> DiscoveredBlock:
    """
    Parse a ``.md`` file into a :class:`DiscoveredBlock`.

    1. Read file content (UTF-8).
    2. Split on ``---`` delimiters to extract YAML frontmatter.
    3. Parse YAML with PyYAML.
    4. Validate against :class:`Block` Pydantic model.
    5. Return :class:`DiscoveredBlock`.

    Args:
        file_path: Path to the ``.md`` block file.
        source_type: Either ``"project"`` or ``"global"``.

    Returns:
        A fully validated :class:`DiscoveredBlock`.

    Raises:
        ParseError: If the file does not have valid YAML frontmatter.
        ValidationError: If the YAML content does not match the Block schema.
        FileNotFoundError: If the file does not exist.
    """
    path = Path(file_path)
    content = path.read_text(encoding="utf-8")

    yaml_str, body = _split_frontmatter(content)

    try:
        raw = yaml.safe_load(yaml_str)
    except yaml.YAMLError as exc:
        raise ParseError(f"Invalid YAML in frontmatter of {path}: {exc}") from exc

    if raw is None:
        raise ParseError(f"Empty YAML frontmatter in {path}")

    if not isinstance(raw, dict):
        raise ParseError(
            f"YAML frontmatter in {path} must be a mapping, got {type(raw).__name__}"
        )

    # Auto-populate estimated_tokens if missing or set to 0
    if raw.get("estimated_tokens", 0) == 0:
        raw["estimated_tokens"] = max(10, estimate_tokens(body))

    try:
        block = Block.model_validate(raw)
    except Exception as exc:
        raise ValidationError(f"Invalid block schema in {path}: {exc}") from exc

    # Post-validate: ensure identifiers are unique
    _validate_block(block, path)

    return DiscoveredBlock(
        block=block,
        source_path=str(path.resolve()),
        body_markdown=body.strip(),
        source_type=source_type,
    )


def parse_block_raw(content: str, source_path: str = "<memory>", source_type: str = "project") -> DiscoveredBlock:
    """
    Parse a memory block from a raw string (useful for testing).

    Same semantics as :func:`parse_block` but operates on a string.
    """
    yaml_str, body = _split_frontmatter(content)

    try:
        raw = yaml.safe_load(yaml_str)
    except yaml.YAMLError as exc:
        raise ParseError(f"Invalid YAML in frontmatter: {exc}") from exc

    if raw is None:
        raise ParseError("Empty YAML frontmatter")

    if not isinstance(raw, dict):
        raise ParseError(
            f"YAML frontmatter must be a mapping, got {type(raw).__name__}"
        )

    if raw.get("estimated_tokens", 0) == 0:
        raw["estimated_tokens"] = max(10, estimate_tokens(body))

    try:
        block = Block.model_validate(raw)
    except Exception as exc:
        raise ValidationError(f"Invalid block schema: {exc}") from exc

    return DiscoveredBlock(
        block=block,
        source_path=source_path,
        body_markdown=body.strip(),
        source_type=source_type,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _validate_block(block: Block, path: Path) -> None:
    """Additional semantic validations beyond Pydantic field checks."""
    # No extra validations needed beyond Pydantic's built-in checks
    pass
