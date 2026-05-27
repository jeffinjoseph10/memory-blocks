---
id: python-coroutine-gotcha
title: Python Coroutine Gotcha with asyncio.run()
created: 2025-03-15T10:30:00+00:00
updated: 2025-05-20T14:22:00+00:00
tags:
  - python
  - asyncio
  - coroutines
  - debugging
  - event-loop
estimated_tokens: 350
priority: 3
triggers:
  file_patterns:
    - "**/*.py"
    - "**/async_*.py"
    - "**/asyncio/**/*.py"
  error_patterns:
    - "RuntimeWarning: coroutine .* was never awaited"
    - "Task was destroyed but it is pending"
    - "RuntimeError: asyncio.run\\(\\) cannot be called from a running event loop"
  keyword_patterns:
    - asyncio
    - coroutine
    - event loop
    - async/await
    - asyncio.run
context: debugging
---
# Python Coroutine Gotcha with asyncio.run()

When using `asyncio.run()` inside a Jupyter notebook or a nested event loop context, you may encounter the dreaded:

```
RuntimeError: asyncio.run() cannot be called from a running event loop
```

## Root Cause

`asyncio.run()` creates a **new** event loop and tries to set it as the current loop. Jupyter notebooks already have an active event loop running in the background. Calling `asyncio.run()` when an event loop is already running triggers this error.

## Solution

Use `await` directly instead of `asyncio.run()`:

```python
# ❌ Don't do this in Jupyter:
result = asyncio.run(my_coroutine())

# ✅ Do this instead:
result = await my_coroutine()
```

For scripts, you can use `asyncio.run()` safely since there's no existing event loop.

## Common Scenarios

1. **Jupyter notebooks**: Always use `await`. Consider using `nest_asyncio` if you must call `asyncio.run()`.

2. **Inside async functions**: If you're already inside `async def`, use `await` to call other coroutines.

3. **Flask routes calling async code**: Use `asyncio.to_thread()` or a dedicated async framework like FastAPI.

## Additional Warnings

- **"coroutine was never awaited"**: You forgot to `await` a coroutine. This is a linter warning — the coroutine runs but its result is discarded.
- **"Task was destroyed but it is pending"**: A background task was garbage-collected before it completed. Make sure to `await` all created tasks.
