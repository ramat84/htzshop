# Workflow

## To ReGenerate LLM optimized agents
Run on claude-cli
```
/regenerate-agents
```

## Orchestrator workflow
To run the orchestrator:
1. Create a md file in docs/plans/user/requirements
2. Run the skill with the requirements file name
For example:

```
/orchestrate docker
```

## Manual workflow

The user sets Requirements, create an md file in docs/plans/llm/requirements

You can use "orchestrator" agent to do the full workflow, or do it step by step

1. "planner" agent turns requirements into a product plan
```
/planner MyRequirement
```

2. "designer" agent turns the plan to an implementation
```
/designer MyRequirement
```

3. "implementor" agent implements the code
```
/implementor MyRequirement
```

4. "test-writer" agent create test cases and find bugs
```
/test-writer MyRequirement
```

