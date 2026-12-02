# Cache: docker

## Questions

| Question | Answer | Who |
|---|---|---|
| Run mode? | Automatic | user |
| Old plan and cache files from an earlier run? | Overwrite them; plan from scratch without reading them | user |
| How to handle a sandbox that needs a supported platform and a Docker sign-in? | Build it and verify where possible; report the criterion as unverified otherwise; install nothing | user |
| Sandbox choice (answer given before the requirement file was last changed) | "Use gVisor if available, otherwise no local sandbox". Superseded: the changed requirement says "otherwise use docker sandboxes" | user, then requirement |
| What does "docker sandboxes" mean? | Docker Sandboxes (`sbx`) | you |
| When is gVisor available? | When the engine lists a `runsc` runtime | you |
| Neither gVisor nor Docker Sandboxes possible? | Start nothing and say what is missing; unsandboxed only by explicit setting | you |
| What if a container cannot work under gVisor? | Report it as a blocker and ask; no silent exception | you |
| What is "close to Amazon Bedrock infrastructure" without AgentCore? | MicroVM-isolated AWS container tasks calling Bedrock Runtime | you |
| What may the containers run without application files? | Server software and configuration; idle process in both API containers | you |
| What does "do not set the db" allow? | Only what the MariaDB image needs to start | requirement, you |
| Which tests are allowed? | Build, configuration, container state, isolation and network paths; no HTTP request, query or Bedrock call | requirement, you |
| Is AWS deployment automation needed? | No: the tasks name a Dockerfile and a Compose file | you |
| One Dockerfile and Compose file or several? | One of each | requirement |
| Which containers may reach the database? | WEB and WEBSITE API | you |
| Docker networks are two-way, so R8 cannot be enforced per direction. Reword it? | Accept the design: R8 covers connections to a service on its listening address (2026-11-30) | user |
| May `.dockerignore` and `.env.example` from an earlier run be replaced? | Yes, replace them (2026-11-30) | user |
| Is Docker Sandboxes the wanted fallback for gVisor? | Yes (2026-11-30) | user |
| Run a real Docker Sandbox to verify the fallback (AC16)? | No, keep it unverified (2026-12-01) | user |
| Does "no app files" also cover the third-party `.py` files the AWS SDK installs in the LLM API image? | No, they are allowed (2026-11-30) | user |
| "Mysql client" in WEB? | Command-line client and PHP `mysqli` | you |
| WEBSITE API language? | PHP | you |
| Which image architecture is required? | Target `linux/amd64` only. Drop the ARM requirement from the plan, design and QA criteria. | user |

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
| https://lists.ubuntu.com/archives/ubuntu-announce/2026-April/000323.html | 2026-12-02 | Which Ubuntu LTS release does the update target? | Ubuntu 26.04 LTS (Resolute Raccoon) | page |
| https://github.com/docker-library/official-images/blob/master/library/mariadb | 2026-12-02 | Which official MariaDB tag provides the Resolute base on amd64? | Stable tag `13.1.2-resolute`; the 12.3 series publishes Noble images. Docker Hub manifest inspection confirmed the Resolute base and amd64 support | page and registry manifest |
