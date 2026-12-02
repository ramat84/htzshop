---
name: regenerate_agents
description: Use when the user runs /regenerate_agents to regenerate the optimized agents in docs/plans/llm/agents from the user agent descriptions in docs/plans/user/agents.
disable-model-invocation: true
---

# Regenerate AI agents

## Task
Your goal is to Re-Generate optimized agents in docs/plans/llm/agents from this directory docs/plans/user/agents.
For each agent, use existing claude agent as a base, and on top of it put the user agent requirements. When there are conflicts, use the user agent as a guide.
For each agent, create the relevant claude skill in .claude/skills directory, keep it's original name.

## Sources
- claude agents can be found here: https://github.com/topics/claude-agents
- claude skills can be found here: https://github.com/alirezarezvani/claude-skills
