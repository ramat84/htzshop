--
name: regenerate_agents
description: Regenerate agents from user description
--

# Regenerate AI agents

## Task
Your goal is to Re-Generate optimized agents in docs/plans/llm/agents from this directory docs/plans/user/agents.
For each agent, use existing claude agent as a base, and on top of it put the user agent requirements. When there are conflicts, use the user agent as a guide.
For each agent, create the relevant claude skill in .claude/skills directory, keep it's original name.
claude agents can be found here: https://github.com/topics/claude-agents

