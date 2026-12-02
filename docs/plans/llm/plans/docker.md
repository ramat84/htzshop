# Plan: Docker infrastructure

## Source

`docs/plans/user/requirements/docker.md`. This plan replaces an earlier one: the requirement now forbids application files, database setup, API setup and tests of the API, database and web pages, asks for one Compose file, and names Docker Sandboxes as the fallback when gVisor is not available.

## Problem and intent

Later tasks will build the shop's website and APIs. They need Docker images and configuration to build into: the same service boundaries locally and on AWS, secured locally by gVisor or Docker Sandboxes, with a dev-only AWS emulator for Bedrock. This task delivers that infrastructure and nothing that runs inside it as application.

## Goals

- One documented command builds and starts the stack in the chosen mode, all containers healthy.
- Only the web server is published to the host.
- Local containers are never run unsandboxed unless someone asks for it explicitly.
- The same images run locally and on AWS; only configuration differs.

## Scope

In scope:

- One multi-stage `Dockerfile` and one `docker-compose.yml`, with the server configuration files, settings example and helper scripts they need.
- Containers: DB, WEB, LLM API, WEBSITE API and a dev-only AWS emulator.
- Short documentation: running locally, the two sandbox modes, where later tasks add code, and the AWS mapping.

Non-goals:

| Non-goal | Reason |
|---|---|
| Application source (PHP, Python or other), web pages, placeholder pages | Prohibited |
| Database schema, data, import, application databases, users or grants | Prohibited ("do not set the db") |
| API routes, handlers, contracts, web frameworks, Bedrock calls; input validation, rate limits and error behavior of an API | Prohibited ("do not set the api") |
| Tests of the API, the database or the web pages | Prohibited |
| Deploying, task definitions, Terraform, CI/CD | The tasks name a Dockerfile and a Compose file |
| Bedrock AgentCore | Excluded by the requirement |
| Building the production microVM | Provided by the AWS service chosen at deployment; only documented here |
| Installing or configuring gVisor, Docker Sandboxes or the Docker daemon | Host prerequisites |
| TLS certificates, public DNS, authentication | Not in the requirement |

## User scenarios

- **Developer, host with gVisor:** creates local secrets once, runs the documented start, and gets a healthy stack whose containers run under gVisor.
- **Developer, host without gVisor:** the same start runs the stack inside a Docker Sandbox. If that is not available either, it stops and says what is missing.
- **Developer of a later task:** adds code at the documented place of a service and changes that service's start command, without redoing the infrastructure.
- **Operator:** builds the images for AWS and supplies settings, secrets and an IAM role.

## Constraints

- Do not create application files such as PHP or Python files, in the repository for the images or inside any container, including files generated during build or start.
- Do not set up the database.
- Do not set up the API.
- Do not test the API, the database or the web pages.
- One Compose file, named `docker-compose.yml`.
- gVisor if available, otherwise Docker Sandboxes.
- Fixed IP addresses locally.
- No Bedrock AgentCore.

## Requirements

### Containers

- **R1** One multi-stage `Dockerfile` defines every image this project builds, one named target per service. One `docker-compose.yml` defines the stack for every environment and mode; no other Compose file exists.
- **R2** DB runs MariaDB with data in persistent storage that survives container re-creation. It starts empty: only what the MariaDB image itself creates, with a root password supplied as a secret and root not usable over the network.
- **R3** WEB is one container running nginx and PHP, with nginx configured to pass PHP requests to the PHP backend. It has a MySQL-compatible command-line client and the PHP `mysqli` extension. Its web directory holds no files.
- **R4** LLM API is a container with a Python runtime and a pinned AWS SDK. It holds no application code and defines no API; an idle process keeps it running.
- **R5** WEBSITE API is a container with a PHP runtime and the PHP `mysqli` extension. It holds no application code and defines no API; an idle process keeps it running.
- **R6** An AWS emulator that offers the Amazon Bedrock Runtime API runs only in the dev environment, from a third-party image that needs no account, licence key or real AWS credentials.
- **R7** Each service has a documented empty code location and a documented service port, so a later task adds code and a start command without changing networks or security settings.

### Network

- **R8** Containers can connect to a service only as in this table. Everything else must fail. "Connect" means reaching a service on the address it listens on: each service listens only where its allowed callers can reach it. Direction is not enforced beyond that on local networks.

| From \ To | WEB | LLM API | WEBSITE API | DB | Emulator |
|---|---|---|---|---|---|
| Host (published port) | yes | no | no | no | no |
| WEB | | yes | yes | yes | no |
| LLM API | no | | yes | no | yes (dev) |
| WEBSITE API | no | no | | yes | no |

- **R9** Only WEB publishes a port to the host, on the loopback interface by default; port and bind address are configurable. The host also cannot reach DB, WEBSITE API, LLM API or the emulator by container address, except where a container needs outbound access, which is documented.
- **R10** Every container has a fixed IP address on every local network it joins. Addresses are documented and the address range is changed in one place. Services reach each other by name, and no image depends on a local address.
- **R11** DB, WEBSITE API and the emulator have no outbound internet access. LLM API has none in dev, and has it outside dev so it can reach Bedrock.

### Operation

- **R12** Each service has a health check showing only that its process is up (and listening, where it listens). It sends no query and requests no page or API route. Services start after what they depend on is healthy, and restart after a crash.
- **R13** Dev is an explicit choice. Without it the emulator is not started, LLM API has no emulator endpoint, and no static AWS credential is set.
- **R14** Settings come from environment variables with a committed example. LLM API receives region and model ID as settings, and outside dev uses the standard AWS credential chain (an IAM role on AWS). In dev it receives the emulator endpoint and dummy credentials.
- **R15** A missing required setting or secret stops the start with a message naming it.
- **R16** Server processes log to standard output and error; logs contain no secrets.

### Security

- **R17** Every container runs its processes as a non-root user, drops all Linux capabilities it does not need, forbids gaining privileges, has a read-only root filesystem with named writable paths, and has memory, CPU and process limits. Any exception is documented with its reason.
- **R18** No container is privileged, uses host networking or mounts the Docker socket.
- **R19** Secrets are never in the repository, images or image history. They are generated locally by a documented step and mounted at run time.
- **R20** Image versions are pinned, and build tools are left out of final images.
- **R21** A documented, scripted start picks the sandbox and says which:
  - the Docker engine lists a `runsc` runtime: every container runs under it;
  - otherwise: the whole stack runs inside a Docker Sandbox, from the same `Dockerfile` and `docker-compose.yml`, with only the WEB port published to the host loopback;
  - neither possible: it starts nothing and names what is missing.
  The script installs nothing, signs in nowhere and changes no Docker daemon configuration.
- **R22** A plain `docker compose up` on the host must not silently run the containers without a sandbox. Running unsandboxed needs an explicit setting.

### AWS fit

- **R23** Images target `linux/amd64` and use bases published for that platform, listen on unprivileged ports, and need no capability or host feature that AWS Fargate does not offer. Documentation maps each container and setting to its AWS equivalent, including microVM isolation and Bedrock access.
- **R24** The DB image uses Ubuntu 26.04 LTS as its base.

## Decisions

| Choice | Reason | Trade-off |
|---|---|---|
| Idle process in both API containers (rejected: a built-in static server as stand-in; images that are never started) | Anything that answers requests would be an API | Their ports cannot be shown to serve anything until a later task |
| Network paths verified with temporary probes on spare ports | Proves isolation without touching the API, database or web pages | Does not show that a real service answers |
| gVisor by default, Docker Sandboxes as fallback, otherwise stop | The requirement; failing closed keeps "secure the local containers" true | A host with neither cannot start the stack without the explicit override |
| A container that cannot work under gVisor is a blocker, not a silent exception | The requirement allows no unsandboxed container | May stop delivery until the owner decides |
| One Compose file, with dev and sandbox mode chosen by profile and settings | The requirement | More variables in one file |
| Segmented networks, one per allowed connection, with each service listening only towards its callers (owner's choice; rejected: packet filtering, which needs a host change or an added capability) | Least privilege between services | A later service that listens on all addresses can be reached in reverse by containers it shares a network with; AWS security groups enforce direction |
| DB root limited to local access, no other users | Secure and leaves database setup to its own task | WEB's client cannot log in until that task creates a user |

## Assumptions

- A1 gVisor is "available" when the Docker engine lists a `runsc` runtime.
- A2 "Docker sandboxes" means Docker Sandboxes (`sbx`), which runs a microVM with its own Docker engine.
- A3 "Use one file" means one Compose file; helper scripts and server configuration files are allowed.
- A4 "Do not create app files" allows configuration files for servers and images, shell scripts that only build, start or check containers, and the files of third-party packages such as the AWS SDK (confirmed by the owner).
- A5 "Do not set the db / api" allows only what a container needs to start.
- A6 "Mysql client" covers both the command-line client and PHP's `mysqli`.
- A7 WEBSITE API will be PHP, following the product's preference for the backend.
- A8 WEB may reach WEBSITE API, since it is exposed to "the other machines"; "expose to other containers" is limited to those that need it (R8).
- A9 Production runs the WEB, LLM API and WEBSITE API images as separate tasks on an AWS service that isolates each in a microVM, such as ECS Fargate, calling Amazon Bedrock Runtime. "In production, set its own microvm" is met by that choice and documented, not deployed.
- A10 Production may use a managed MariaDB instead of the DB container.
- A11 Building images, starting containers and checking their process, configuration, isolation and network paths are not tests of the API, database or web pages. No HTTP request, SQL query or Bedrock call is made by a test.

## Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| Docker's name resolution on custom networks may fail under gVisor | Services cannot find each other | Fixed addresses (R10) allow static name entries; verify under gVisor |
| Docker Sandboxes needs a supported platform and a Docker sign-in, and may not run Compose or fixed addresses as the host does | Fallback fails on some hosts | R21 stops with a message; report the fallback unverified where it cannot be run |
| No request is ever made to the emulator | Its Bedrock support is known only from its documentation | State it; the LLM API task must verify it, and real Bedrock before release |
| Idle containers pass health checks while doing nothing | Healthy does not mean working | Documented; the API tasks replace start command and health check |
| Later database work may need data imported at image build | DB image or storage may need changes | R7 documents where that task plugs in |
| Hardening breaks MariaDB or nginx on a read-only filesystem | Containers crash | R12; verify a start from empty storage |
| WEB, and LLM API outside dev, have outbound access and are reachable by container address from a Linux host | Weaker than the table suggests | Documented (R9); security groups apply it on AWS |
| Fixed address range collides with an existing network | Stack does not start | R10: one setting |
| "Deployed to AWS" may be expected to include deployment | Gap at release | Non-goal; confirm with the owner |

## Done when

No criterion may be checked with a request to the API, a database query or a web page request.

| # | Given, when, then | Covers |
|---|---|---|
| AC1 | Given a clean checkout with generated secrets, when the dev stack is built and started from empty storage, then all five containers become healthy | R1, R2, R12 |
| AC2 | Given the repository and built images, when inspected, then there is one Dockerfile and one Compose file, no application source of ours, an empty web and code directory in each service, and no database init script, application user or API route | R1, R2, R4, R5, R7 |
| AC3 | Given the images, when inspected, then WEB has nginx and PHP running with PHP passing configured, the command-line client and `mysqli`; LLM API has Python and the pinned AWS SDK; WEBSITE API has PHP and `mysqli` | R3, R4, R5 |
| AC4 | Given the running stack, when published ports are inspected and the addresses of non-WEB containers are probed from the host on spare ports, then only WEB is published, on loopback by default, and the rest are unreachable except as documented | R9 |
| AC5 | Given the running stack, when each pair in R8 is probed with temporary listeners on spare ports, bound to the destination's documented listen addresses, then allowed paths connect and all others fail | R8 |
| AC6 | Given the stack, when it is re-created, then each container has its documented address; when the range setting changes, then it starts on the new range | R10 |
| AC7 | Given the running dev stack, when outbound connections are tried from DB, LLM API, WEBSITE API and the emulator, then they fail | R11 |
| AC8 | Given a file written to DB's data storage, when DB is re-created, then the file is still there | R2 |
| AC9 | Given the configuration without dev, when rendered, then there is no emulator, emulator endpoint or static AWS credential, region and model ID are passed in, and LLM API has an outbound path | R6, R11, R13, R14 |
| AC10 | Given a required secret or setting is missing, when a start is attempted, then it fails naming it | R15 |
| AC11 | Given a container's main process is killed, when observed, then the container restarts and becomes healthy | R12 |
| AC12 | Given the running containers, when inspected, then they meet R17 and R18, with only documented exceptions | R17, R18 |
| AC13 | Given the repository, images, image history and logs, when searched for the generated secrets, then none is found | R16, R19 |
| AC14 | Given the build files and images, when inspected, then versions are pinned, build tools are absent, every base supports `linux/amd64` and ports are unprivileged | R20, R23 |
| AC15 | Given an engine with `runsc`, when the documented start runs, then every container runs under `runsc`, all are healthy, and AC4, AC5 and AC7 hold | R21 |
| AC16 | Given an engine without `runsc` and a working Docker Sandboxes, when the documented start runs, then the stack is healthy inside a sandbox with only the WEB port published to host loopback; given neither, then nothing starts and the message names what is missing | R21 |
| AC17 | Given default settings, when `docker compose up` runs where `runsc` is absent, then it fails instead of starting unsandboxed | R22 |
| AC18 | Given the documentation, when followed, then both modes, the code locations and the AWS mapping are described and match the files | R7, R23 |
| AC19 | Given the built DB image, when its OS metadata is inspected, then `ID=ubuntu` and `VERSION_ID="26.04"` | R24 |
