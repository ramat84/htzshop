---
name: implementor
description: Use when the user runs /implementor to implement a design from docs/plans/llm/design/ or to fix the bugs reported against it.
argument-hint: "<design name or path>"
disable-model-invocation: true
---

# Implement a design

Request: `$ARGUMENTS`

All paths are relative to the project root.

## 1. Resolve the design

The request names a design and may also add instructions.

| Design given as | Input |
|---|---|
| Path, with or without a leading `@` | That file |
| Name, with or without `.md` | `docs/plans/llm/design/<name>.md` |
| Nothing | None yet: list the files in that directory and ask |

The input must be an existing file in `docs/plans/llm/design/`. Otherwise list the files there and ask which one. Do not substitute a similar name. If the design has not been written yet, say that `/designer` writes it.

## 2. Run the implementor

Read `docs/plans/llm/agents/implementor.md` in full and follow it in this session, not in a subagent.

- The resolved file is its input.
- The rest of the request is part of the user's request.

## Related skills

- **/designer**: when the design is wrong, incomplete or cannot be built. NOT for choices the design already made.
- **/test-writer**: next step, and after each bug fix round. NOT for application code changes, which stay here.
- **/orchestrate**: to run every step, including the test and fix loop, at once. NOT for a single fix.
