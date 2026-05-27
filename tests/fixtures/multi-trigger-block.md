---
id: multi-trigger-block
title: Multi-Trigger Test Block
created: 2025-01-01T00:00:00+00:00
updated: 2025-02-01T00:00:00+00:00
tags:
  - python
  - async
  - sqlalchemy
estimated_tokens: 250
priority: 4
triggers:
  file_patterns:
    - "**/async_*.py"
    - "src/db/**/*.py"
  error_patterns:
    - "RuntimeError:.*event loop"
    - "IntegrityError.*duplicate"
  keyword_patterns:
    - asyncio
    - sqlalchemy
    - session
    - database
    - async
context: known-bug
---
# Multi-Trigger Test Block

This block has multiple triggers for testing scoring.
