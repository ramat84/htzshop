# Cache: docker

## Questions

| Question | Answer | Who |
|---|---|---|
| Run mode? | Automatic | user |
| Old plan and cache files from an earlier run? | Overwrite them; plan from scratch without reading them | user |
| How to handle the microVM requirement, given that Docker Sandboxes needs a supported platform and a Docker sign-in? | Build it and verify where possible; report the criterion as unverified otherwise; install nothing | user |
| What does "builtin microvm sandboxes" mean? | Docker Sandboxes (`sbx`) | you |
| What is "close to Amazon Bedrock infrastructure" without AgentCore? | Microvm-isolated AWS container tasks calling Bedrock Runtime | you |
| Is application code needed? | Minimal services that prove the call chain; no product features | you |
| Is AWS deployment automation needed? | No: the task names a Dockerfile and a Compose file | you |
| One Dockerfile or several? | One multi-stage file, as the requirement says "Dockerfile" | requirement |
| Which containers may reach the database? | WEB and WEBSITE API | you |

## Web calls

| URL | Date | Question | Answer | Read |
|---|---|---|---|---|
| https://docs.docker.com/ai/sandboxes/ , /get-started/ , /architecture/ , /install/ , /usage/ , /faq/ | 2026-11-30 | What is Docker Sandboxes and what does it need? | CLI `sbx`; each sandbox is a microVM with its own Docker daemon; Linux support is Ubuntu 24.04+ with KVM; `sbx login` (Docker account) is the documented sign-in; local use is free | page |
| https://docs.docker.com/ai/sandboxes/install/ | 2026-11-30 | How is it installed on Linux? | `docker-sbx` package from Docker's apt repository; other distributions untested and unsupported | page |
| https://docs.docker.com/ai/sandboxes/usage/ , https://docs.docker.com/reference/cli/sbx/create/ | 2026-11-30 | Running an ordinary app and publishing ports? | `sbx create --name <n> shell <dir>`, `sbx exec -it <n> bash`; `sbx port publish <n> 8080:3000`, `sbx port ls`, `sbx port unpublish`; `sbx exec` has no detached mode. Default bind address and persistence of publications not stated. Compose is not mentioned by name | page |
| https://docs.docker.com/ai/governance/local/ and related policy pages | 2026-11-30 | Default egress policy? | Preset must be chosen (`sbx policy init balanced`); balanced is default-deny with an allowlist; `sbx policy allow network <host>`; whether Docker Hub is in it is not stated | page |
| https://docs.docker.com/ai/sandboxes/workflows/automation/ | 2026-11-30 | Headless use? | `sbx login --username <id> --password-stdin`; `--no-input`; create the workspace directory first | page |
| Search: Docker Sandboxes compose and ports | 2026-11-30 | Compose inside a sandbox? | Community guides run `docker compose up` inside it; services must bind 0.0.0.0 inside the sandbox | search result |
| https://github.com/ministackorg/ministack , https://floci.io/floci/services/bedrock-runtime/ , https://docs.localstack.cloud/aws/services/bedrock/ | 2026-11-30 | Which emulators serve Bedrock Runtime? | MiniStack (MIT, Converse and InvokeModel), Floci (Converse and InvokeModel, stub backend), LocalStack (Converse and InvokeModel). Account or token needs not established | search result |
| https://docs.aws.amazon.com/AmazonECS/latest/developerguide/security-fargate-ec2.html | 2026-11-30 | Does Fargate isolate tasks? | Each task runs in its own isolated virtual environment, sharing no kernel, CPU, memory or network interface with other tasks | search result |
