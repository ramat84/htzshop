---
name: test-writer
description: Use when the user runs /test-writer to write and run tests for an implemented design from docs/plans/llm/design/ and report its bugs.
argument-hint: "<design name or path>"
disable-model-invocation: true
---

# Test a design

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

## 2. Run the test writer

Read `docs/plans/llm/agents/test-writer.md` in full and follow it in this session, not in a subagent, so it can start its own subagents.

- The resolved file is its input.
- The rest of the request is part of the user's request.
- Running this skill is the user's request to start the subagents the agent file names.

## Related skills

- **/implementor**: to fix the bugs in `docs/plans/llm/qa/`. NOT for test changes, which stay here.
- **/designer**: when expected behavior is undefined or contradictory. NOT for bugs in code that follows the design.
- **/orchestrate**: to run the test and fix loop until everything passes. NOT for testing alone.
