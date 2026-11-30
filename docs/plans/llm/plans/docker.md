# Plan: Docker infrastructure

## Source

`docs/plans/user/requirements/docker.md`

## Problem and intent

The shop needs a container setup that developers can run locally with the same service boundaries as production on AWS: a database, a web server, an LLM API and a website API. It must be secure by default, isolated locally in a microVM, and usable without a real AWS account in development.

## Goals

- One command starts the whole development stack, all services healthy.
- Only the web server is reachable from the host.
- The same images run locally and on AWS; only configuration differs.
- Model calls can be tested locally without AWS credentials or cost.

## Scope

In scope:

- A `Dockerfile` and a `docker-compose.yml`, with the configuration files and helper scripts they need.
- Containers: DB, WEB, LLM API, WEBSITE API, and a dev-only AWS emulator.
- Minimal service code, only enough to prove health, connectivity and the call chain.
- Local microVM isolation with Docker Sandboxes.
- Short documentation: running locally, running in the sandbox, and what changes on AWS.

Non-goals:

| Non-goal | Reason |
|---|---|
| Product search, UI, database schema, catalog import | Not part of the Docker requirement |
| AWS deployment automation (task definitions, Terraform, CI/CD) and deploying | The task asks for a Dockerfile and a Compose file |
| Bedrock AgentCore | Excluded by the requirement |
| Production microVM setup | The requirement says production provides its own |
| TLS certificates and public DNS | Terminated by the production load balancer |
| User accounts and authentication | Out of scope for the product |

## User scenarios

- **Developer:** creates local secrets once, starts the dev stack, opens the web port, and sends a request that travels WEB → LLM API → WEBSITE API and the model emulator, and back.
- **Developer who wants isolation:** starts the same stack inside a Docker Sandbox and reaches only the web port from the host.
- **Operator:** builds the images and runs them on AWS with real Bedrock, supplying settings, secrets and an IAM role. No image changes.

## Requirements

### Containers

- **R1** A single multi-stage `Dockerfile` builds every image this project builds, one named target per service. `docker-compose.yml` defines the stack.
- **R2** DB runs MariaDB with data in persistent storage that survives container re-creation.
- **R3** WEB is one container running nginx and a PHP backend, with a MySQL-compatible command-line client installed that can connect to DB.
- **R4** LLM API is a Python service. It accepts calls from WEB, gets results from WEBSITE API, calls the model through the Amazon Bedrock Runtime API, and returns one response containing both.
- **R5** WEBSITE API is an HTTP service that returns results to its callers and reads them from DB. Minimal results are enough: they must show that the database was queried.
- **R6** WEB offers one request endpoint that forwards a text query to LLM API and returns its answer.
- **R7** An AWS emulator that serves the Bedrock Runtime API runs only in the dev environment. It needs no account, licence key or real AWS credentials.

### Network

- **R8** Connections are limited to this table. Everything else must fail.

| From \ To | WEB | LLM API | WEBSITE API | DB | Emulator |
|---|---|---|---|---|---|
| Host | yes | no | no | no | no |
| WEB | | yes | yes | yes | no |
| LLM API | no | | yes | no | yes (dev) |
| WEBSITE API | no | no | | yes | no |

- **R9** Only WEB publishes a port to the host. By default it listens on the loopback interface only; port and bind address are configurable.
- **R10** Every container has a fixed IP address on every local network it joins. The addresses are documented, and the address range can be changed in one place if it collides with an existing network. Services address each other by name, so nothing in an image depends on a local IP.
- **R11** DB, WEBSITE API and the emulator have no outbound internet access. LLM API has none in dev, and has it outside dev so it can reach Bedrock.

### Operation

- **R12** Each service has a health check. Services start only after the services they depend on are healthy, and restart after a crash.
- **R13** Starting without the dev option never starts the emulator and never points LLM API at it.
- **R14** Settings come from environment variables. Outside dev, AWS credentials come from the standard AWS credential chain (an IAM role on AWS), and region and model ID are configurable. A missing required setting or secret stops the service with a message naming it.
- **R15** Failures are contained: if a dependency is down, slow or returns an error, the caller gets an error status and a generic message within a bounded time, with no stack trace, credential or internal address. The stack recovers without a restart when the dependency returns.
- **R16** Input at WEB is validated: wrong method, malformed body, empty query and oversized query are rejected before any model call. Request rate to the query endpoint is limited, because model calls cost money.
- **R17** Logs go to standard output and error and contain no secrets.

### Security

- **R18** Every container we build runs its processes as a non-root user. Every container drops all Linux capabilities it does not need, forbids gaining privileges, has a read-only root filesystem with named writable paths, and has memory, CPU and process limits. Any exception is documented with its reason.
- **R19** No container is privileged, uses host networking or mounts the Docker socket.
- **R20** Secrets are never in the repository, images or image history. They are generated or supplied locally and mounted at run time. Each database client has its own user with only the rights it needs; no service uses the database root account.
- **R21** Image versions are pinned, and build tools are left out of final images.
- **R22** The whole stack can be run inside a Docker Sandbox (microVM) with documented, scripted steps, publishing only the web port to the host.

### AWS fit

- **R23** Images are built only from bases available for `linux/amd64` and `linux/arm64`, listen on unprivileged ports, and need no capability or host feature that AWS Fargate does not offer. Documentation maps each container and setting to its AWS equivalent.

## Decisions

| Choice | Reason | Trade-off |
|---|---|---|
| Docker Sandboxes for the local microVM, holding the whole stack | The microVM sandbox built into the Docker toolset; keeps Compose networks and fixed IPs | Isolates the stack from the host, not services from each other; containers do that |
| Segmented networks | Least privilege between services | More networks and addresses to maintain |
| LLM API has no database access | It gets results from WEBSITE API, as required | Any data it needs must be offered by that API |
| `docker-compose.yml` is production-like; dev is an explicit addition | The emulator cannot reach production by accident | Developers must ask for dev mode |
| Minimal service code | Proves the infrastructure without inventing product behavior | The stack is not the shop yet |

## Assumptions

- A1 "Builtin microvm sandboxes" means Docker Sandboxes (`sbx`).
- A2 Production runs the WEB, LLM API and WEBSITE API images as separate tasks on an AWS service that isolates each in a microVM, such as ECS Fargate, calling Amazon Bedrock Runtime. "Bedrock infrastructure" cannot mean AgentCore, which is excluded.
- A3 Production may use a managed MariaDB instead of the DB container; database host, port and credentials are therefore settings.
- A4 "Expose to other containers" is limited to the containers that need the connection (R8).
- A5 WEB may call WEBSITE API, since it is exposed to "the other machines".
- A6 The model need not be real in dev: a canned or locally generated emulator reply proves the integration.
- A7 Conversation history and streaming responses are not needed.

## Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| Docker Sandboxes needs a supported platform, hardware virtualization and a Docker account sign-in | R22 cannot be verified everywhere | Script and document it; report it unverified where the prerequisites are missing; the stack also runs on a plain Docker engine |
| The sandbox restricts outbound traffic by default | Image pulls fail inside it | Document the hosts that must be allowed |
| The emulator differs from Bedrock (response content, IAM, model access, quotas) | Dev success does not prove production success | Use only standard SDK calls; state that a real Bedrock test is needed before release |
| Fixed address range collides with a host network | Stack does not start | R10: one setting to change it |
| Hardening breaks a service (database or web server writing to a read-only path) | Containers crash | R12 health checks; test from empty storage |
| WEB keeps outbound access, because it publishes a host port | A compromised WEB could call out | Other hardening limits it; production controls egress |
| Minimal query endpoint has no authentication | Anyone who can reach it can spend model calls | Loopback default (R9), rate limit (R16); add access control before public release |
| "Deployed to AWS" may be expected to include deployment automation | Gap at release | Listed as a non-goal; confirm with the requirement owner |

## Done when

| # | Given, when, then | Covers |
|---|---|---|
| AC1 | Given a clean checkout with generated secrets, when the dev stack is built and started, then all five containers become healthy | R1, R2, R7, R12 |
| AC2 | Given the running stack, when published ports are listed and probed from the host, then only the WEB port is reachable, on loopback by default | R9 |
| AC3 | Given the running stack, when each connection in R8 is tried from each container, then allowed ones succeed and all others fail | R8 |
| AC4 | Given the stack, when it is re-created, then every container has its documented address; when the range setting is changed, then it starts on the new range | R10 |
| AC5 | Given the dev stack, when a valid query is posted to WEB, then the response contains database-backed results from WEBSITE API and a model reply from the emulator | R4, R5, R6, R7 |
| AC6 | Given the running stack, when the `mysql`-compatible client in WEB logs in to DB with WEB's own user, then a query succeeds | R3, R20 |
| AC7 | Given a database row written before, when DB is re-created, then the row is still there | R2 |
| AC8 | Given WEBSITE API, DB or the emulator is stopped, when a query is posted, then a generic error returns within the time limit; after it is started again, queries succeed | R12, R15 |
| AC9 | Given the running stack, when invalid queries are posted or the rate is exceeded, then they are rejected with a 4xx status and no model call | R16 |
| AC10 | Given the configuration without the dev option, when it is rendered, then there is no emulator, no emulator endpoint and no static AWS credential, and LLM API can reach outside | R11, R13, R14 |
| AC11 | Given a required setting or secret is missing, when a service starts, then it fails with a message naming it | R14 |
| AC12 | Given the running dev stack, when outbound connections are tried from DB, LLM API, WEBSITE API and the emulator, then they fail | R11 |
| AC13 | Given the running containers, when inspected, then they meet R18 and R19, with only documented exceptions | R18, R19 |
| AC14 | Given the repository, images, image history and logs, when searched for the generated secrets, then none is found; each database user lacks administrative rights | R17, R20 |
| AC15 | Given the build files and images, when inspected, then versions are pinned, build tools are absent, and every base offers both architectures | R21, R23 |
| AC16 | Given a host meeting the sandbox prerequisites, when the documented script runs, then the stack is healthy inside a Docker Sandbox and only the web port is reachable from the host | R22 |
| AC17 | Given the documentation, when followed, then running locally and in the sandbox work, and each container and setting has an AWS equivalent | R22, R23 |
