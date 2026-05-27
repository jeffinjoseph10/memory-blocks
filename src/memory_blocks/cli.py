"""
Memory Blocks — Click CLI.

Provides the ``memory-blocks`` command with subcommands:
``load``, ``create``, ``check``, and ``stats``.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from datetime import timezone
from pathlib import Path
from typing import List
from typing import Optional
from typing import Tuple

import click

from memory_blocks.budget import select_blocks
from memory_blocks.discover import discover
from memory_blocks.discover import detect_project_dir
from memory_blocks.discover import discover_block_files
from memory_blocks.discover import GLOBAL_BLOCKS_DIR
from memory_blocks.discover import PROJECT_BLOCKS_RELATIVE
from memory_blocks.engine import DEFAULT_THRESHOLD
from memory_blocks.engine import DEFAULT_WEIGHTS
from memory_blocks.engine import match_blocks
from memory_blocks.models import ContextType
from memory_blocks.models import Priority
from memory_blocks.parser import ParseError
from memory_blocks.parser import ValidationError
from memory_blocks.parser import parse_block
from memory_blocks.report import generate_report
from memory_blocks.utils import estimate_tokens


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _validate_weights(ctx, param, value):
    """Validate --weights option: must be three floats."""
    if value is None:
        return DEFAULT_WEIGHTS
    if len(value) != 3:
        raise click.BadParameter("Must provide exactly 3 values: file error keyword")
    return tuple(float(v) for v in value)


def _resolve_project_dir(project_dir: Optional[str]) -> Path:
    """Resolve --project-dir to a Path, auto-detecting if needed."""
    if project_dir:
        return Path(project_dir).resolve()
    return detect_project_dir()


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------

@click.group()
@click.option(
    "--project-dir",
    default=None,
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    help="Project root to scan for .memory/blocks/ (auto-detected if omitted).",
)
@click.option(
    "--verbose", "-v",
    is_flag=True,
    help="Show debug-level logs.",
)
@click.pass_context
def main(ctx, project_dir, verbose):
    """Memory Blocks — Manage and query Markdown memory blocks with YAML frontmatter."""
    ctx.ensure_object(dict)
    ctx.obj["project_dir"] = _resolve_project_dir(project_dir)
    ctx.obj["verbose"] = verbose


# ---------------------------------------------------------------------------
# load — Score, rank, select blocks within token budget
# ---------------------------------------------------------------------------

@main.command("load")
@click.option(
    "--file", "file_path",
    default=None,
    type=click.Path(exists=False),
    help="File path for pattern matching (e.g., current editor file).",
)
@click.option(
    "--error", "error_text",
    default=None,
    type=str,
    help="Error text for error pattern matching.",
)
@click.option(
    "--keyword", "-k", "keywords",
    multiple=True,
    default=None,
    help="Task keywords (repeatable: -k debug -k coroutine).",
)
@click.option(
    "--include-global",
    is_flag=True,
    help="Include blocks from ~/.memory-blocks/blocks/.",
)
@click.option(
    "--token-cap",
    default=None,
    type=int,
    help="Max tokens to load (default: 4000, 0=unlimited).",
)
@click.option(
    "--weights",
    nargs=3,
    type=float,
    default=None,
    callback=_validate_weights,
    help="Custom scoring weights: file error keyword (default: 0.25 0.5 0.25).",
)
@click.option(
    "--threshold",
    default=DEFAULT_THRESHOLD,
    type=float,
    help="Minimum total score (default: 0.1).",
)
@click.option(
    "--format", "output_format",
    default="text",
    type=click.Choice(["text", "json", "raw"]),
    help="Output format: text, json, raw (default: text).",
)
@click.pass_context
def load_cmd(
    ctx,
    file_path,
    error_text,
    keywords,
    include_global,
    token_cap,
    weights,
    threshold,
    output_format,
):
    """Load matching memory blocks for the given context.

    Scores, ranks, and selects blocks within the token budget.
    """
    project_dir = ctx.obj["project_dir"]
    verbose = ctx.obj["verbose"]

    # Resolve token cap
    if token_cap is None:
        token_cap = int(os.environ.get("MEMORY_BLOCKS_TOKEN_CAP", "4000"))

    # Combine keywords
    keyword_str = ", ".join(keywords) if keywords else None

    # Discover and parse blocks
    if verbose:
        click.echo(f"Discovering blocks from project_dir={project_dir}", err=True)
    blocks = discover(project_dir=project_dir, include_global=include_global)

    if verbose:
        click.echo(f"  Found {len(blocks)} block(s)", err=True)

    if not blocks:
        if output_format == "json":
            click.echo(json.dumps([]))
        else:
            click.echo("No memory blocks found.")
        return

    # Match / score
    results = match_blocks(
        blocks=blocks,
        file_path=file_path,
        error_text=error_text,
        keywords=keyword_str,
        weights=weights,
        threshold=threshold,
    )

    if verbose:
        click.echo(f"  {len(results)} block(s) above threshold ({threshold})", err=True)

    if not results:
        if output_format == "json":
            click.echo(json.dumps([]))
        else:
            click.echo("No matching blocks found above the score threshold.")
        return

    # Budget selection
    if token_cap > 0:
        selected = select_blocks(results, token_cap)
        if verbose:
            used = sum(m.block.block.estimated_tokens for m in selected)
            click.echo(f"  Selected {len(selected)} block(s) within {used}/{token_cap} tokens", err=True)
    else:
        selected = results

    # Output
    if output_format == "json":
        _output_json(selected)
    elif output_format == "raw":
        _output_raw(selected)
    else:
        _output_text(selected, token_cap)


def _output_json(selected: list) -> None:
    """Output selected blocks as JSON."""
    data = []
    for mr in selected:
        b = mr.block
        data.append({
            "id": b.block.id,
            "title": b.block.title,
            "score": round(mr.total_score, 4),
            "file_score": round(mr.file_score, 4),
            "error_score": round(mr.error_score, 4),
            "keyword_score": round(mr.keyword_score, 4),
            "estimated_tokens": b.block.estimated_tokens,
            "priority": int(b.block.priority),
            "context": b.block.context.value,
            "tags": b.block.tags,
            "source_path": b.source_path,
            "source_type": b.source_type,
            "body_markdown": b.body_markdown,
            "triggers": {
                "file_patterns": b.block.triggers.file_patterns,
                "error_patterns": b.block.triggers.error_patterns,
                "keyword_patterns": b.block.triggers.keyword_patterns,
            },
        })
    click.echo(json.dumps(data, indent=2, default=str))


def _output_raw(selected: list) -> None:
    """Output raw markdown of selected blocks separated by '---'."""
    for i, mr in enumerate(selected):
        if i > 0:
            click.echo("\n---\n")
        click.echo(mr.block.body_markdown)


def _output_text(selected: list, token_cap: int) -> None:
    """Output formatted human-readable report."""
    total_tokens = sum(m.block.block.estimated_tokens for m in selected)

    # Header
    cap_display = f"{total_tokens:,} / {token_cap:,}" if token_cap > 0 else f"{total_tokens:,} (unlimited)"
    click.echo("┌" + "─" * 68 + "┐")
    click.echo(f"│ Memory Blocks — {len(selected)} blocks selected ({cap_display} tokens)".ljust(68) + " │")
    click.echo("├" + "─" * 68 + "┤")
    click.echo(f"│ {'#':<4} {'Score':<8} {'Priority':<10} {'Tokens':<8} {'ID':<32}│")
    click.echo("├" + "─" * 68 + "┤")

    for idx, mr in enumerate(selected, 1):
        b = mr.block
        priority_label = _priority_label(b.block.priority)
        click.echo(
            f"│ {idx:<4} {mr.total_score:<8.2f} {priority_label:<10} "
            f"{b.block.estimated_tokens:<8} {b.block.id:<32}│"
        )

    click.echo("└" + "─" * 68 + "┘")
    click.echo()

    # Detailed output per block
    for mr in selected:
        b = mr.block
        click.echo(f"--- {b.block.id} (score: {mr.total_score:.2f}) ---")
        click.echo(f"Title: {b.block.title}")
        click.echo(f"Path: {b.source_path}")
        click.echo(f"Priority: {b.block.priority.name} ({b.block.priority.value}) | Context: {b.block.context.value}")
        click.echo(f"Tags: {', '.join(b.block.tags) if b.block.tags else '(none)'}")
        click.echo()
        click.echo(b.body_markdown)
        click.echo()


def _priority_label(priority: Priority) -> str:
    """Return a short label for a priority level."""
    labels = {
        Priority.CRITICAL: "5 (CRIT)",
        Priority.VERY_HIGH: "4 (VHIGH)",
        Priority.HIGH: "3 (HIGH)",
        Priority.MEDIUM: "2 (MED)",
        Priority.LOW: "1 (LOW)",
    }
    return labels.get(priority, str(int(priority)))


# ---------------------------------------------------------------------------
# create — Interactive wizard for new block skeleton
# ---------------------------------------------------------------------------

@main.command("create")
@click.option("--id", "block_id", default=None, help="Block ID (slug; auto-generated from title if omitted).")
@click.option("--title", default=None, help="Block title (prompted if omitted).")
@click.option("--priority", default=None, type=int, help="Priority 1-5 (default: 3).")
@click.option("--context", "context_str", default=None, help="Context type: debugging, known-bug, architecture, pattern, workflow.")
@click.option("--tags", "tags_str", default=None, help="Comma-separated tags.")
@click.option("--global", "is_global", is_flag=True, help="Create in ~/.memory-blocks/blocks/ instead of project.")
@click.option("--project-dir", default=None, type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.pass_context
def create_cmd(ctx, block_id, title, priority, context_str, tags_str, is_global, project_dir):
    """Create a new memory block interactively."""
    pd = _resolve_project_dir(project_dir) if project_dir else ctx.obj.get("project_dir", detect_project_dir())

    # Determine target directory
    if is_global:
        target_dir = GLOBAL_BLOCKS_DIR
    else:
        target_dir = pd / PROJECT_BLOCKS_RELATIVE

    target_dir.mkdir(parents=True, exist_ok=True)

    # Interactive prompts for missing values
    if not title:
        title = click.prompt("Title")

    if not block_id:
        # Auto-generate from title
        block_id = title.lower().replace(" ", "-").replace(".", "-")
        # Remove non-slug chars
        import re
        block_id = re.sub(r"[^a-z0-9_-]", "", block_id)
        block_id = re.sub(r"^[^a-z0-9]+", "", block_id)
        if not block_id:
            block_id = "memory-block"
        click.echo(f"Auto-generated ID: {block_id}")

    if priority is None:
        priority = click.prompt(
            "Priority (1-5)",
            type=click.IntRange(1, 5),
            default=3,
        )

    if context_str is None:
        context_str = click.prompt(
            "Context (debugging/known-bug/architecture/pattern/workflow)",
            type=click.Choice([c.value for c in ContextType]),
            default="debugging",
        )

    if tags_str is None:
        tags_str = click.prompt("Tags (comma-separated)", default="")

    tags = [t.strip() for t in tags_str.split(",") if t.strip()]

    # File patterns (multi-line)
    click.echo("File patterns (glob, one per line, blank to finish):")
    file_patterns = []
    while True:
        line = click.prompt("", default="", show_default=False, prompt_suffix="")
        if not line.strip():
            break
        file_patterns.append(line.strip())

    # Error patterns (multi-line)
    click.echo("Error patterns (regex, one per line, blank to finish):")
    error_patterns = []
    while True:
        line = click.prompt("", default="", show_default=False, prompt_suffix="")
        if not line.strip():
            break
        error_patterns.append(line.strip())

    # Keyword patterns (multi-line)
    click.echo("Keyword patterns (one per line, blank to finish):")
    keyword_patterns = []
    while True:
        line = click.prompt("", default="", show_default=False, prompt_suffix="")
        if not line.strip():
            break
        keyword_patterns.append(line.strip())

    # Build YAML frontmatter
    now = datetime.now().astimezone()
    now_iso = now.isoformat()

    import yaml

    frontmatter = {
        "id": block_id,
        "title": title,
        "created": now_iso,
        "updated": now_iso,
        "tags": tags,
        "estimated_tokens": 0,
        "priority": priority,
        "triggers": {
            "file_patterns": file_patterns,
            "error_patterns": error_patterns,
            "keyword_patterns": keyword_patterns,
        },
        "context": context_str,
    }

    # Write file
    file_path = target_dir / f"{block_id}.md"

    if file_path.exists():
        if not click.confirm(f"{file_path} already exists. Overwrite?"):
            click.echo("Aborted.")
            return

    yaml_dump = yaml.dump(frontmatter, default_flow_style=False, sort_keys=False, allow_unicode=True)
    content = f"---\n{yaml_dump}---\n# {title}\n\n<!-- Write your explanation, code examples, and fix here -->\n"

    file_path.write_text(content, encoding="utf-8")

    est_tokens = estimate_tokens(content)
    click.echo(f"\n✓ Block created: {file_path}")
    click.echo(f"  (estimated {est_tokens} tokens — consider writing the body content now)")


# ---------------------------------------------------------------------------
# check — Validate block files
# ---------------------------------------------------------------------------

@main.command("check")
@click.option("--project-dir", default=None, type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option("--fix", is_flag=True, help="Auto-fix minor issues (e.g., missing trailing newline).")
@click.option("--stale", "show_stale", is_flag=True, help="Show freshness status alongside validation results.")
@click.option("--include-global", is_flag=True, help="Also check ~/.memory-blocks/blocks/.")
@click.pass_context
def check_cmd(ctx, project_dir, fix, show_stale, include_global):
    """Validate all .md block files in the blocks directories."""
    pd = _resolve_project_dir(project_dir) if project_dir else ctx.obj["project_dir"]

    file_paths = discover_block_files(project_dir=pd, include_global=include_global)

    if not file_paths:
        click.echo("No block files found.")
        return

    valid_count = 0
    failed = []

    for fp in file_paths:
        try:
            parse_block(fp)
            valid_count += 1
        except (ParseError, ValidationError) as exc:
            failed.append((fp, str(exc)))
        except Exception as exc:
            failed.append((fp, str(exc)))

    # Report
    if valid_count:
        click.echo(f"✓ {valid_count} block(s) valid")
    if failed:
        click.echo(f"✗ {len(failed)} block(s) failed validation")
        click.echo()
        for fp, err in failed:
            click.echo(f"  {fp}")
            click.echo(f"    - error: {err}")
        if fix:
            click.echo()
            click.echo("Note: --fix only handles minor issues like trailing newlines. Please fix schema errors manually.")

    # Show freshness if --stale requested
    if show_stale and valid_count > 0:
        from memory_blocks.report import generate_report as _gen

        click.echo()
        click.echo("Freshness check:")
        report = _gen(project_dir=pd, git_dir=pd, include_global=include_global)
        for b in report["blocks"]:
            icon = "⚠️" if b["status"] == "stale" else "✅"
            click.echo(f"  {icon} {b['id']} — {b['status']}")


# ---------------------------------------------------------------------------
# stats — Show statistics
# ---------------------------------------------------------------------------

@main.command("stats")
@click.option("--project-dir", default=None, type=click.Path(exists=True, file_okay=False, dir_okay=True))
@click.option("--include-global", is_flag=True, help="Include ~/.memory-blocks/blocks/ in stats.")
@click.option("--by-context", is_flag=True, help="Group by context type.")
@click.option("--by-tag", is_flag=True, help="Group by tag.")
@click.option("--by-priority", is_flag=True, help="Group by priority tier.")
@click.pass_context
def stats_cmd(ctx, project_dir, include_global, by_context, by_tag, by_priority):
    """Show statistics about the block collection."""
    pd = _resolve_project_dir(project_dir) if project_dir else ctx.obj["project_dir"]

    blocks = discover(project_dir=pd, include_global=include_global)

    if not blocks:
        click.echo("No memory blocks found.")
        return

    # Show all groupings if none specified
    if not any([by_context, by_tag, by_priority]):
        by_context = by_tag = by_priority = True

    project_count = sum(1 for b in blocks if b.source_type == "project")
    global_count = sum(1 for b in blocks if b.source_type == "global")
    total_tokens = sum(b.block.estimated_tokens for b in blocks)
    avg_tokens = total_tokens // len(blocks) if blocks else 0
    avg_priority = sum(int(b.block.priority) for b in blocks) / len(blocks) if blocks else 0

    click.echo()
    click.echo("Memory Blocks Summary")
    click.echo("─" * 30)
    click.echo(f"  Total blocks:        {len(blocks)} ({project_count} project + {global_count} global)")
    click.echo(f"  Total tokens:        {total_tokens:,}")
    click.echo(f"  Average tokens:      {avg_tokens}")
    click.echo(f"  Average priority:    {avg_priority:.1f} / 5")

    if by_context:
        click.echo()
        click.echo("By Context:")
        context_groups: dict[str, list] = {}
        for b in blocks:
            ctx_val = b.block.context.value
            context_groups.setdefault(ctx_val, []).append(b)
        for ctx_val in sorted(context_groups.keys()):
            group = context_groups[ctx_val]
            pct = len(group) / len(blocks) * 100
            tk = sum(b.block.estimated_tokens for b in group)
            click.echo(f"  {ctx_val:<15} {len(group):>3} ({pct:5.1f}%)  {tk:>8,} tokens")

    if by_priority:
        click.echo()
        click.echo("By Priority:")
        priority_labels = {5: "5 (critical)", 4: "4 (very high)", 3: "3 (high)", 2: "2 (medium)", 1: "1 (low)"}
        priority_groups: dict[int, list] = {}
        for b in blocks:
            p = int(b.block.priority)
            priority_groups.setdefault(p, []).append(b)
        for p in sorted(priority_groups.keys(), reverse=True):
            group = priority_groups[p]
            pct = len(group) / len(blocks) * 100
            tk = sum(b.block.estimated_tokens for b in group)
            label = priority_labels.get(p, str(p))
            click.echo(f"  {label:<16} {len(group):>3} ({pct:5.1f}%)  {tk:>8,} tokens")

    if by_tag:
        click.echo()
        click.echo("Top Tags:")
        tag_counts: dict[str, int] = {}
        for b in blocks:
            for tag in b.block.tags:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        for tag, count in sorted(tag_counts.items(), key=lambda x: (-x[1], x[0]))[:20]:
            click.echo(f"  {tag:<20} {count:>3} blocks")

    click.echo()


# ---------------------------------------------------------------------------
# report — Generate CI report with freshness, velocity, token savings
# ---------------------------------------------------------------------------


@main.command("report")
@click.option(
    "--project-dir",
    default=None,
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    help="Project root to scan (auto-detected if omitted).",
)
@click.option(
    "--include-global",
    is_flag=True,
    help="Include blocks from ~/.memory-blocks/blocks/.",
)
@click.option(
    "--git-dir",
    default=None,
    type=click.Path(exists=True, file_okay=False, dir_okay=True),
    help="Git repository path for history analysis (default: same as --project-dir).",
)
@click.option(
    "--output", "output_file",
    default=None,
    type=click.Path(dir_okay=False, writable=True),
    help="Write JSON report to file instead of stdout.",
)
@click.pass_context
def report_cmd(ctx, project_dir, include_global, git_dir, output_file):
    """Generate a JSON report for CI: freshness, debugging velocity, token savings."""
    pd = _resolve_project_dir(project_dir) if project_dir else ctx.obj["project_dir"]
    gd = Path(git_dir).resolve() if git_dir else pd

    if ctx.obj.get("verbose"):
        click.echo(f"Generating report for project_dir={pd} git_dir={gd}", err=True)

    report = generate_report(
        project_dir=pd,
        git_dir=gd,
        include_global=include_global,
    )

    json_output = json.dumps(report, indent=2, default=str)

    if output_file:
        Path(output_file).write_text(json_output, encoding="utf-8")
        click.echo(f"Report written to {output_file}")
    else:
        click.echo(json_output)
