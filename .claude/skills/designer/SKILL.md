---
name: designer
description: Use when the user runs /designer to turn a plan from docs/plans/llm/plans/ into a code design.
argument-hint: "<plan name or path | all>"
disable-model-invocation: true
---

# Design a plan

Request: `$ARGUMENTS`

All paths are relative to the project root.

## 1. Resolve the plan

The request names a plan and may also add instructions.

| Plan given as | Input |
|---|---|
| Path, with or without a leading `@` | That file |
| Name, with or without `.md` | `docs/plans/llm/plans/<name>.md` |
| `all` | Every `.md` file in `docs/plans/llm/plans/` |
| Nothing | None yet: list the files in that directory and ask |

The input must be an existing file in `docs/plans/llm/plans/`. Otherwise list the files there and ask which one. Do not substitute a similar name. If the plan has not been written yet, say that `/planner` writes it.

## 2. Run the designer

Read `docs/plans/llm/agents/designer.md` in full and follow it in this session, not in a subagent.

- The resolved file is its input.
- The rest of the request is part of the user's request.

## Related skills

- **/planner**: when the plan is missing, or the design shows the plan is wrong. NOT for technical choices, which belong here.
- **/implementor**: next step, once the design is written. NOT while the design leaves decisions open.
- **/orchestrate**: to run every step at once. NOT for redoing the design alone.
