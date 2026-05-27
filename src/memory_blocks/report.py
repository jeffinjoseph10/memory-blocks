"""
Memory Blocks — Report generation for CI integration.

Provides ``generate_report()`` which collects freshness, debugging velocity,
and token savings metrics for all discovered blocks. Designed to be called
from the ``memory-blocks report`` CLI command.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime
from datetime import timezone
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional

from memory_blocks.discover import discover
from memory_blocks.discover import PROJECT_BLOCKS_RELATIVE
from memory_blocks.models import DiscoveredBlock


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_report(
    project_dir: Path,
    git_dir: Optional[Path] = None,
    include_global: bool = False,
) -> dict:
    """
    Main entry point. Returns the full JSON-serializable report dict.

    1. Discover blocks via :func:`memory_blocks.discover.discover`.
    2. For each block:
       a. Check freshness (git hash comparison)
       b. Compute velocity (git log before/after)
       c. Estimate token savings
    3. Compute overall health score.
    """
    git_dir = git_dir or project_dir
    generated_at = datetime.now(timezone.utc).isoformat()

    blocks = discover(project_dir=project_dir, include_global=include_global)

    hashes_cache_path = git_dir / ".memory" / "blocks" / ".hashes.json"
    hashes_cache = _load_hashes_cache(hashes_cache_path)

    block_reports: list[dict] = []

    for db in blocks:
        freshness = check_freshness(db, git_dir, hashes_cache, hashes_cache_path)
        velocity = compute_velocity(db, git_dir)
        token_savings = _compute_token_savings(db, velocity)

        status = "fresh"
        if freshness["is_stale"]:
            status = "stale"

        block_reports.append({
            "id": db.block.id,
            "title": db.block.title,
            "status": status,
            "estimated_tokens": db.block.estimated_tokens,
            "priority": int(db.block.priority),
            "file_hash_match": not freshness["is_stale"],
            "debugging_velocity": {
                "before_blocks": velocity.get("commits_before_12m", 0) if velocity else 0,
                "after_blocks": velocity.get("commits_after_12m", 0) if velocity else 0,
                "improvement_pct": velocity.get("velocity_change_pct", 0.0) if velocity else 0.0,
            },
            "token_savings": {
                "estimated_loads": token_savings["estimated_loads"],
                "tokens_saved": token_savings["tokens_saved"],
                "tokens_per_load": token_savings["tokens_per_load"],
            },
        })

    # Persist updated hashes
    _save_hashes_cache(hashes_cache_path, hashes_cache)

    # Compute summary
    total_blocks = len(block_reports)
    fresh_blocks = sum(1 for b in block_reports if b["status"] == "fresh")
    stale_blocks = sum(1 for b in block_reports if b["status"] == "stale")
    total_tokens_saved = sum(b["token_savings"]["tokens_saved"] for b in block_reports)
    improvements = [
        b["debugging_velocity"]["improvement_pct"]
        for b in block_reports
        if b["debugging_velocity"]["before_blocks"] > 0
        or b["debugging_velocity"]["after_blocks"] > 0
    ]
    avg_improvement_pct = (
        sum(improvements) / len(improvements) if improvements else 0.0
    )
    health_score = compute_health_score(block_reports, total_blocks)

    return {
        "generated_at": generated_at,
        "project": project_dir.name,
        "blocks": block_reports,
        "summary": {
            "total_blocks": total_blocks,
            "fresh_blocks": fresh_blocks,
            "stale_blocks": stale_blocks,
            "total_tokens_saved": total_tokens_saved,
            "avg_improvement_pct": round(avg_improvement_pct, 1),
            "health_score": round(health_score),
        },
    }


# ---------------------------------------------------------------------------
# Freshness checking
# ---------------------------------------------------------------------------


def check_freshness(
    block: DiscoveredBlock,
    git_dir: Path,
    hashes_cache: dict,
    hashes_cache_path: Path,
) -> dict:
    """
    Compare trigger file git hashes against cached values.

    Returns a dict with: is_stale, stale_patterns, trigger_files, last_verified.
    """
    block_id = block.block.id
    file_patterns = block.block.triggers.file_patterns

    if not file_patterns:
        return {
            "is_stale": False,
            "stale_patterns": [],
            "trigger_files": {},
            "last_verified": datetime.now(timezone.utc).isoformat(),
        }

    current_hashes: dict[str, list[str]] = {}
    stale_patterns: list[str] = []

    for pattern in file_patterns:
        pattern_hashes = _git_hash_files(git_dir, pattern)
        current_hashes[pattern] = pattern_hashes

        # Compare against cached
        cached_block = hashes_cache.get("blocks", {}).get(block_id, {})
        cached_hashes = cached_block.get("file_hashes", {}).get(pattern, [])

        if set(pattern_hashes) != set(cached_hashes):
            stale_patterns.append(pattern)

    # Update cache for this block
    now = datetime.now(timezone.utc).isoformat()
    hashes_cache.setdefault("blocks", {})[block_id] = {
        "last_verified": now,
        "file_hashes": current_hashes,
    }

    cached_block = hashes_cache.get("blocks", {}).get(block_id, {})
    last_verified = cached_block.get("last_verified", now)

    return {
        "is_stale": len(stale_patterns) > 0,
        "stale_patterns": stale_patterns,
        "trigger_files": current_hashes,
        "last_verified": last_verified,
    }


# ---------------------------------------------------------------------------
# Debugging velocity
# ---------------------------------------------------------------------------


def compute_velocity(
    block: DiscoveredBlock,
    git_dir: Path,
) -> Optional[dict]:
    """
    Analyze git log for error_pattern and keyword_pattern matches
    in 12 months before vs after block.created.

    Returns None if block has no error_patterns or keyword_patterns.
    """
    error_patterns = block.block.triggers.error_patterns
    keyword_patterns = block.block.triggers.keyword_patterns

    if not error_patterns and not keyword_patterns:
        return None

    created = block.block.created
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)

    # 12-month window
    year_secs = 365 * 24 * 60 * 60
    import time as _time
    before_start_ts = max(0, created.timestamp() - year_secs)
    after_end_ts = min(_time.time(), created.timestamp() + year_secs)

    def _fmt_ts(ts: float) -> str:
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")

    before_start = _fmt_ts(before_start_ts)
    created_str = created.strftime("%Y-%m-%d")
    after_end = _fmt_ts(after_end_ts)

    commits_before = 0
    commits_after = 0

    all_patterns = list(error_patterns) + list(keyword_patterns)

    for pattern in all_patterns:
        if not pattern:
            continue
        # Escape single quotes for shell
        safe_pattern = pattern.replace("'", "'\"'\"'")

        # Before
        try:
            result = subprocess.run(
                [
                    "git", "log",
                    f"--after={before_start}",
                    f"--before={created_str}",
                    "--all", "--oneline",
                    f"--grep={safe_pattern}",
                    "--", ".",
                ],
                capture_output=True,
                text=True,
                cwd=str(git_dir),
                timeout=30,
            )
            if result.returncode == 0 and result.stdout.strip():
                commits_before += len(result.stdout.strip().splitlines())
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            pass

        # After
        try:
            result = subprocess.run(
                [
                    "git", "log",
                    f"--after={created_str}",
                    f"--before={after_end}",
                    "--all", "--oneline",
                    f"--grep={safe_pattern}",
                    "--", ".",
                ],
                capture_output=True,
                text=True,
                cwd=str(git_dir),
                timeout=30,
            )
            if result.returncode == 0 and result.stdout.strip():
                commits_after += len(result.stdout.strip().splitlines())
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            pass

    if commits_before == 0 and commits_after == 0:
        return {
            "commits_before_12m": 0,
            "commits_after_12m": 0,
            "velocity_change_pct": 0.0,
            "trend": "unknown",
        }

    velocity_change_pct = (
        (commits_after - commits_before) / max(commits_before, 1)
    ) * 100

    if velocity_change_pct < -10:
        trend = "improving"
    elif velocity_change_pct > 10:
        trend = "worsening"
    else:
        trend = "stable"

    return {
        "commits_before_12m": commits_before,
        "commits_after_12m": commits_after,
        "velocity_change_pct": round(velocity_change_pct, 1),
        "trend": trend,
    }


# ---------------------------------------------------------------------------
# Health score
# ---------------------------------------------------------------------------


def compute_health_score(
    block_reports: list[dict],
    total_blocks: int,
) -> float:
    """
    Weighted composite score [0, 100].

    - freshness_score (40%): (fresh_blocks / total_blocks) * 100
    - relevance_score (30%): average improvement_pct mapped to 0-100
    - token_efficiency_score (30%): based on blocks having token savings
    """
    if total_blocks == 0:
        return 0.0

    # Freshness (40%)
    fresh_blocks = sum(1 for b in block_reports if b["status"] == "fresh")
    freshness_score = (fresh_blocks / total_blocks) * 100

    # Relevance / velocity (30%)
    improvements = [
        b["debugging_velocity"]["improvement_pct"]
        for b in block_reports
        if b["debugging_velocity"]["before_blocks"] > 0
        or b["debugging_velocity"]["after_blocks"] > 0
    ]
    if improvements:
        avg_improvement = sum(improvements) / len(improvements)
        # Map: -100% improvement → 100, +100% worsening → 0
        relevance_score = max(0, min(100, 50 - avg_improvement * 0.5))
    else:
        relevance_score = 50  # neutral if no velocity data

    # Token efficiency (30%)
    blocks_with_savings = sum(
        1 for b in block_reports if b["token_savings"]["tokens_saved"] > 0
    )
    if total_blocks > 0:
        efficiency_score = (blocks_with_savings / total_blocks) * 100
    else:
        efficiency_score = 0

    health = (
        0.4 * freshness_score
        + 0.3 * relevance_score
        + 0.3 * efficiency_score
    )

    return round(health, 1)


# ---------------------------------------------------------------------------
# Token savings estimation
# ---------------------------------------------------------------------------


def _compute_token_savings(block: DiscoveredBlock, velocity: Optional[dict]) -> dict:
    """
    Estimate token savings based on estimated_tokens and estimated load count.

    estimated_loads is derived from the after-creation commit count matching
    the block's triggers — each such commit represents a potential session
    where the block would have been loaded.
    """
    estimated_tokens = block.block.estimated_tokens

    if velocity and velocity.get("commits_after_12m", 0) > 0:
        estimated_loads = velocity["commits_after_12m"]
        # Cap at a reasonable maximum
        estimated_loads = min(estimated_loads, 200)
    else:
        estimated_loads = 1

    tokens_saved = estimated_tokens * estimated_loads

    return {
        "estimated_loads": estimated_loads,
        "tokens_saved": tokens_saved,
        "tokens_per_load": estimated_tokens,
    }


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------


def _git_hash_files(git_dir: Path, pattern: str) -> list[str]:
    """
    Run ``git ls-files <pattern>`` then ``git hash-object`` on each matched file
    to get content hashes. Returns list of hash strings.
    """
    hashes: list[str] = []
    try:
        ls_result = subprocess.run(
            ["git", "ls-files", pattern],
            capture_output=True,
            text=True,
            cwd=str(git_dir),
            timeout=10,
        )
        if ls_result.returncode != 0 or not ls_result.stdout.strip():
            return hashes

        files = ls_result.stdout.strip().splitlines()
        for f in files:
            try:
                hash_result = subprocess.run(
                    ["git", "hash-object", f],
                    capture_output=True,
                    text=True,
                    cwd=str(git_dir),
                    timeout=5,
                )
                if hash_result.returncode == 0:
                    hashes.append(hash_result.stdout.strip())
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                continue
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass

    return sorted(hashes)


# ---------------------------------------------------------------------------
# Hash cache sidecar (.hashes.json)
# ---------------------------------------------------------------------------


def _load_hashes_cache(path: Path) -> dict:
    """Load the .hashes.json sidecar file, returning default if missing."""
    if not path.exists():
        return {"version": 1, "updated_at": "", "blocks": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"version": 1, "updated_at": "", "blocks": {}}


def _save_hashes_cache(path: Path, cache: dict) -> None:
    """Persist the .hashes.json sidecar file."""
    cache["version"] = 1
    cache["updated_at"] = datetime.now(timezone.utc).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, indent=2, default=str), encoding="utf-8")
