"""
Memory Blocks — Pydantic data models for memory blocks.

Defines the core data structures: Block, Triggers, DiscoveredBlock, MatchResult,
and supporting enums (Priority, ContextType).
"""

from datetime import datetime
from enum import IntEnum
from enum import StrEnum
from typing import List
from typing import Optional

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator


class Priority(IntEnum):
    """Importance tier for a memory block (1 = lowest, 5 = highest)."""
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    VERY_HIGH = 4
    CRITICAL = 5


class ContextType(StrEnum):
    """Category of knowledge captured in a memory block."""
    DEBUGGING = "debugging"
    KNOWN_BUG = "known-bug"
    ARCHITECTURE = "architecture"
    PATTERN = "pattern"
    WORKFLOW = "workflow"


class Triggers(BaseModel):
    """Patterns that determine when a block is relevant."""
    file_patterns: List[str] = Field(
        default_factory=list,
        description="Glob patterns for matching file paths (e.g., **/*.py)",
    )
    error_patterns: List[str] = Field(
        default_factory=list,
        description="Regex patterns for matching error text",
    )
    keyword_patterns: List[str] = Field(
        default_factory=list,
        description="Keywords/topics for semantic matching",
    )


class Block(BaseModel):
    """A single memory block — YAML frontmatter + markdown body."""

    id: str = Field(
        ...,
        description="Unique slug/ID; must match ^[a-z0-9][a-z0-9_-]*$",
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
    )
    title: str = Field(..., description="Human-readable title")
    created: datetime = Field(..., description="ISO 8601 creation timestamp")
    updated: datetime = Field(..., description="ISO 8601 last-updated timestamp")
    tags: List[str] = Field(default_factory=list)
    estimated_tokens: int = Field(
        ...,
        ge=10,
        le=100_000,
        description="Estimated token count of the markdown body",
    )
    priority: Priority = Field(
        default=Priority.MEDIUM,
        description="Importance tier 1-5, 5=most important",
    )
    triggers: Triggers = Field(default_factory=Triggers)
    context: ContextType = Field(
        default=ContextType.DEBUGGING,
        description="Category of knowledge",
    )

    @field_validator("updated")
    @classmethod
    def updated_not_before_created(cls, v: datetime, info) -> datetime:
        if "created" in info.data and v < info.data["created"]:
            raise ValueError("updated must be >= created")
        return v


class DiscoveredBlock(BaseModel):
    """A block loaded from disk, with its source path and body."""

    block: Block
    source_path: str  # Absolute path to the .md file
    body_markdown: str  # The markdown content after the YAML frontmatter
    source_type: str  # "project" or "global"

    model_config = ConfigDict(arbitrary_types_allowed=True)


class MatchResult(BaseModel):
    """Scoring result for a single block against a query."""

    block: DiscoveredBlock
    file_score: float = 0.0
    error_score: float = 0.0
    keyword_score: float = 0.0
    total_score: float = 0.0

    model_config = ConfigDict(arbitrary_types_allowed=True)
