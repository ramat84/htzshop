# Agent sources

The agents in [`../agents/`](../agents/) are modified versions of public Claude agents found through <https://github.com/topics/claude-agents>, combined with the definitions in [`../../user/agents/`](../../user/agents/). Where the two conflict, the user definition wins.

| Agent | Base | Commit | License |
|---|---|---|---|
| `orchestrator` | [agency-agents-fork: `specialized/agents-orchestrator.md`](https://github.com/daehounan/agency-agents-fork/blob/cab119bffd67c51bd656af72ac329ae61b6a25ac/specialized/agents-orchestrator.md) | `cab119b` | [MIT](LICENSE-agency-agents.txt) |
| `planner` | [agency-agents-fork: `product/product-manager.md`](https://github.com/daehounan/agency-agents-fork/blob/cab119bffd67c51bd656af72ac329ae61b6a25ac/product/product-manager.md) | `cab119b` | [MIT](LICENSE-agency-agents.txt) |
| `designer` | [claude-night-market: `plugins/attune/agents/project-architect.md`](https://github.com/athola/claude-night-market/blob/77b5cabe7deb127ab98dc09df31f9f3ece02f3ad/plugins/attune/agents/project-architect.md) | `77b5cab` | [MIT](LICENSE-claude-night-market.txt) |
| `implementor` | [claude-night-market: `plugins/attune/agents/project-implementer.md`](https://github.com/athola/claude-night-market/blob/77b5cabe7deb127ab98dc09df31f9f3ece02f3ad/plugins/attune/agents/project-implementer.md) | `77b5cab` | [MIT](LICENSE-claude-night-market.txt) |
| `test-writer` | [AI-Rig: `plugins/cc_foundry/agents/qa-specialist.md`](https://github.com/Borda/AI-Rig/blob/b870f11e267c6d1301aa16f885366e4e1cfc2b08/plugins/cc_foundry/agents/qa-specialist.md), with [`test-validation.md`](https://github.com/Borda/AI-Rig/blob/b870f11e267c6d1301aa16f885366e4e1cfc2b08/plugins/cc_foundry/references/qa-specialist/test-validation.md) | `b870f11` | [Apache-2.0](LICENSE-ai-rig.txt), [notice](NOTICE-ai-rig.txt) |

## Skills

The skills in [`../../../../.claude/skills/`](../../../../.claude/skills/) run these agents. They follow the [claude-skills authoring standard](https://github.com/alirezarezvani/claude-skills/blob/b0f2dfc1c27038155a910f7bc045d68b6e583a93/SKILL-AUTHORING-STANDARD.md) (`b0f2dfc`, [MIT](LICENSE-claude-skills.txt)) where it fits a thin command wrapper: a short workflow that loads the agent file, and a "Related skills" section saying when to use each neighbor and when not. Its domain-knowledge patterns (reference files, scripts, proactive triggers) are left out, because the agent files hold that knowledge.

## What changed from the bases

All bases were shortened and rewritten for this workflow. Removed: personas, claimed memory, their own plugins, commands and state files, frontmatter settings (`model`, `tools`, `maxTurns`, `isolation`), and example output unrelated to this project.

| Agent | Kept from the base | Replaced because the user definition differs |
|---|---|---|
| `orchestrator` | Quality gates, evidence rule, 3-attempt limit, handoffs, failure handling, status and completion reports | Autonomous-only run (asks for the mode first); task-by-task developer/QA pipeline (five user steps); added a context strategy (subagents with short reports, codegraph, rtk) |
| `planner` | Problem-first rules, scope discipline, discovery to definition phases, pre-mortem, requirements document structure | Roadmap, go-to-market, launch and sprint work; technical considerations (plan holds no code or technical design) |
| `designer` | Analysis to technology-selection workflow, architecture patterns, component and data model structure, quality checks | Single `implementation-plan.md` output (one design file per plan) |
| `implementor` | Prepare, execute, validate loop, quality gates, blocker report, systematic debugging | Test-first suite writing (tests belong to `test-writer`); docstrings and comments (documentation is separate); parallel task execution (design order); added package tools (uv, Composer) and a `serve.sh` per service |
| `test-writer` | Black-box testing, case progression, test design rules, edge-case checklist, fail-proof check, severity levels | Python-only scope and no JavaScript tests (Puppeteer, PHP and Python); public-surface-only default (unit tests required) |
