---
name: orchestrate
description: Use when the user runs /orchestrate to build a requirement file from docs/plans/user/requirements/ end to end.
argument-hint: "<requirement name or path | all> [automatic | user involved]"
disable-model-invocation: true
---

# Orchestrate a requirement

Request: `$ARGUMENTS`

All paths are relative to the project root.

## 1. Resolve the requirement

The request names a requirement and may also state a mode or add instructions.

| Requirement given as | Input |
|---|---|
| Path, with or without a leading `@` | That file |
| Name, with or without `.md` | `docs/plans/user/requirements/<name>.md` |
| `all` | Every `.md` file in `docs/plans/user/requirements/` |
| Nothing | None yet: list the files in that directory and ask |

The input must be an existing file in `docs/plans/user/requirements/`. Otherwise list the files there and ask which one, in either mode. Do not substitute a similar name.

## 2. Run the orchestrator

Read `docs/plans/llm/agents/orchestrator.md` in full and follow it in this session, not in a subagent.

- The resolved file is its input.
- The rest of the request is part of the user's request, so a mode stated there needs no question.
- Running this skill is the user's request to start the subagents the pipeline names.

## Related skills

- **/planner**, **/designer**, **/implementor**, **/test-writer**: to run or redo a single step and review its output before continuing. NOT for an end-to-end run.
- **/regenerate_agents**: after editing a definition in `docs/plans/user/agents/`. NOT to build a feature.
