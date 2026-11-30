> [!NOTE]
> This file was generated from [`docs/plans/user/README.md`](user/README.md), with step details taken from the agent files in [`docs/plans/llm/agents/`](llm/agents/).
> Don't edit it by hand: change the source files, then generate it again.

# Development Workflow

This guide explains how to turn a **requirement** you write into **planned, designed, implemented and tested code** using a set of AI agents.

## Contents

- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Write a requirement](#write-a-requirement)
- [Option A: Orchestrator workflow](#option-a-orchestrator-workflow)
- [Option B: Manual workflow](#option-b-manual-workflow)
- [Directory layout](#directory-layout)
- [Maintaining the agents](#maintaining-the-agents)

## Quick start

1. Create a requirement file, for example `docs/plans/user/requirements/MyRequirement.md`.
2. Run the orchestrator:

   ```
   run @docs/plans/llm/agents/orchestrator.md agent for @docs/plans/user/requirements/MyRequirement.md
   ```

3. Choose **Automatic** or **User involved** when it asks.

> [!TIP]
> In every command in this guide, replace `MyRequirement` with the name of your requirement file. The same name follows the feature through every step.

## How it works

```mermaid
flowchart LR
    R([Requirement]) --> P[planner]
    P -->|plan| D[designer]
    D -->|design| I[implementor]
    I -->|code| T[test-writer]
    T -->|bug report| I
    T --> V([Verified feature])
```

| Step | Agent | Role | Reads | Produces |
|:---:|---|---|---|---|
| 1 | [`planner`](llm/agents/planner.md) | Product manager | Requirement | Product plan |
| 2 | [`designer`](llm/agents/designer.md) | Code architect | Plan | Code design |
| 3 | [`implementor`](llm/agents/implementor.md) | Developer | Design, bug report if present | Code and code documentation |
| 4 | [`test-writer`](llm/agents/test-writer.md) | Test writer | Design and plan | Tests and bug report |

The [`orchestrator`](llm/agents/orchestrator.md) agent runs all four steps for you, then test runs the code and fixes what fails.

| Choose | When you want |
|---|---|
| [Orchestrator workflow](#option-a-orchestrator-workflow) | One command that takes a requirement all the way to tested code |
| [Manual workflow](#option-b-manual-workflow) | To review each output before starting the next step, or to redo a single step |

## Write a requirement

Requirements are the only input you need to write. Create one Markdown file per requirement in [`docs/plans/user/requirements/`](user/requirements/).

There is no mandatory format. A structure that works well:

```markdown
### Role
The expertise to apply, for example: Act as a Senior DevOps Engineer

### Task
What should be built

### Details
Behavior, constraints and limitations
```

See [`docker.md`](user/requirements/docker.md) for a full example.

> [!TIP]
> The planner only asks about things your requirement leaves open and that change the plan. The more precise the file, the fewer questions you get.

## Option A: Orchestrator workflow

Run the orchestrator in your main session and point it to the requirement file:

```
run @docs/plans/llm/agents/orchestrator.md agent for @docs/plans/user/requirements/MyRequirement.md
```

### Pick a mode

Unless your request already states it, the orchestrator first asks how involved you want to be:

| Mode | What happens at each question or approval |
|---|---|
| **Automatic** | It continues with the safest reasonable option, records it as an assumption and lists it in the final report. |
| **User involved** | It asks you. You approve the plan, the design, the implementation, the test report and each fix round. |

In **both** modes it stops and asks before:

- installing software
- deleting or overwriting work it did not create
- deploying or publishing
- spending money or using credentials
- changing a requirement that cannot be met

### What it does

1. Runs `planner`, `designer`, `implementor` and `test-writer` in order, checking each output.
2. Starts the system, runs all tests and checks the acceptance criteria.
3. Fixes failures and tests again. It stops when everything passes, after 3 fix rounds, or after a round without progress.
4. Reports each step's status and outputs, test results, assumptions and anything unfinished.

The feature is done only when all tests pass and every acceptance criterion is verified.

## Option B: Manual workflow

First [write the requirement file](#write-a-requirement). Then run the steps **in order**, reviewing each output before you continue.

### Step 1: Plan

The `planner` agent turns the requirement into a short product plan, without code.

```
run @docs/plans/llm/agents/planner.md for @docs/plans/user/requirements/MyRequirement.md
```

- **Output:** `docs/plans/llm/plans/MyRequirement.md`
- **Also saves:** questions, answers and web research in `docs/plans/llm/cache/MyRequirement.md`
- **Needs:** the [superpowers](https://github.com/obra/superpowers) plugin. The planner asks permission to install it if it is missing.
- **Check:** scope, assumptions and acceptance criteria, then approve the plan.

### Step 2: Design

The `designer` agent turns the plan into a code structure: files, interfaces, dependencies and ordered tasks.

```
run @docs/plans/llm/agents/designer.md for @docs/plans/llm/plans/MyRequirement.md
```

- **Output:** `docs/plans/llm/design/MyRequirement.md`
- **Check:** technical decisions, and that every requirement is covered.

### Step 3: Implement

The `implementor` agent builds the code exactly as designed, verifying each task.

```
run @docs/plans/llm/agents/implementor.md for @docs/plans/llm/design/MyRequirement.md
```

- **Output:** the code, in the locations the design sets, and its documentation in `docs/code/`
- **Standards:** PSR-12 for PHP, PEP 8 for Python, type hints, and prepared statements for database input.
- **Check:** the report of completed tasks, verification results and any deviations.

### Step 4: Test

The `test-writer` agent writes and runs the tests, and reports the bugs it finds.

```
run @docs/plans/llm/agents/test-writer.md for @docs/plans/llm/design/MyRequirement.md
```

- **Output:** tests in `tests/MyRequirement/`, and the report in `docs/plans/llm/qa/MyRequirement.md`
- **Covers:** browser automation, unit, sanity, regression, API, syntax, visual and performance tests, where they apply.
- **Check:** failed tests and reported bugs.

### If bugs are found

The `test-writer` never changes application code. Run [step 3](#step-3-implement) again, so the `implementor` fixes the bugs in the report, then run [step 4](#step-4-test) again.

## Directory layout

Output directories are created as the agents run.

```
docs/
├── code/                  # Code documentation (implementor)
└── plans/
    ├── README.md          # This guide (generated)
    ├── user/              # Written by you
    │   ├── README.md      #   Source of this guide
    │   ├── requirements/  #   Your requirement files
    │   └── agents/        #   Source agent definitions
    └── llm/               # Generated by the LLM
        ├── agents/        #   LLM-optimized agents
        ├── plans/         #   Product plans (planner)
        ├── cache/         #   Questions, answers, research (planner)
        ├── design/        #   Code designs (designer)
        └── qa/            #   Test and bug reports (test-writer)
tests/                     # Tests, one directory per requirement
```

## Maintaining the agents

The agents in `docs/plans/llm/agents/` are generated from the definitions in [`docs/plans/user/agents/`](user/agents/). To change an agent, edit its source definition, then regenerate with this prompt:

```
/goal Generate optimized agents in docs/plans/llm/agents from this directory docs/plans/user/agents
```

Afterwards, generate this guide again so its step details stay current.
