---
name: planner
description: Use when the user runs /planner to turn a requirement file from docs/plans/user/requirements/ into a product plan.
argument-hint: "<requirement name or path | all>"
disable-model-invocation: true
---

# Plan a requirement

Request: `$ARGUMENTS`

All paths are relative to the project root.

## 1. Resolve the requirement

The request names a requirement and may also add instructions.

| Requirement given as | Input |
|---|---|
| Path, with or without a leading `@` | That file |
| Name, with or without `.md` | `docs/plans/user/requirements/<name>.md` |
| `all` | Every `.md` file in `docs/plans/user/requirements/` |
| Nothing | None yet: list the files in that directory and ask |

The input must be an existing file in `docs/plans/user/requirements/`. Otherwise list the files there and ask which one. Do not substitute a similar name.

## 2. Run the planner

Read `docs/plans/llm/agents/planner.md` in full and follow it in this session, not in a subagent.

- The resolved file is its input.
- The rest of the request is part of the user's request.

## Related skills

- **/orchestrate**: to take the requirement through every step at once. NOT for reviewing the plan before design starts.
- **/designer**: next step, once the plan is written. NOT while the plan still has open questions.
- **/regenerate_agents**: to change how the planner works, after editing `docs/plans/user/agents/planner.md`. NOT to change one plan.
