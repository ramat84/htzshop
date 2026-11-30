# Workflow

## To ReGenerate LLM optimized agents
Run on claude-cli
```
/goal @docs/plans/user/skills/regenerate_agents.md
```

## Orchestrator workflow
Just run the orchestrator, and point to the requirements file, for example:

```
run @docs/plans/llm/agents/orchestrator.md agent for @docs/plans/user/requirements/MyRequirement.md
```

## Manual workflow

The user sets Requirements, create an md file in docs/plans/llm/requirements

You can use "orchestrator" agent to do the full workflow, or do it step by step

1. "planner" agent turns requirements into a product plan
```
run @docs/plans/llm/agents/planner.md for @docs/plans/user/requirements/MyRequirement.md
```

2. "designer" agent turns the plan to an implementation
```
run @docs/plans/llm/agents/designer.md for @docs/plans/llm/plans/MyRequirement.md
```

3. "implementor" agent implements the code
```
run @docs/plans/llm/agents/implementor.md for @docs/plans/llm/design/MyRequirement.md
```

4. "test-writer" agent create test cases and find bugs
```
run @docs/plans/llm/agents/test-writer.md for @docs/plans/user/design/MyRequirement.md
```

