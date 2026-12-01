# Docker: AWS mapping

Production runs the images as separate tasks on AWS and calls Amazon Bedrock Runtime. Deployment is out of scope: this file maps the local stack to AWS, and nothing here has been deployed. Bedrock AgentCore is not used. The local stack is described in [docker-local.md](docker-local.md).

## Containers

| Local | AWS |
|---|---|
| `web` image | ECS Fargate service; image in ECR |
| `llm-api` image | ECS Fargate service; image in ECR |
| `website-api` image | ECS Fargate service; image in ECR |
| `db` | Amazon RDS for MariaDB, in a series that RDS offers (it may be older than the local one); enable and require TLS |
| `aws-emulator` | None: Amazon Bedrock Runtime |
| gVisor or Docker Sandbox | Fargate runs each task in its own isolated virtual environment (microVM) |

Build and push each image for both platforms:

```bash
docker buildx build --platform linux/amd64,linux/arm64 --target <name> --tag <repository>:<tag> --push .
```

Every base image is published for both platforms. The `linux/arm64` images have not been built; build and check them before release.

## Settings

| Local setting | AWS |
|---|---|
| `CONTAINER_RUNTIME` | None: Fargate isolates each task in a microVM |
| `SUBNET_PREFIX` | None: VPC subnets. Fixed addresses, MAC addresses and `extraHosts` are not used |
| `WEB_BIND_ADDRESS` | None: a load balancer with TLS forwards to WEB port 8080 |
| `WEB_PORT` | The load balancer listener port |
| `SECRETS_DIR` | Secrets Manager |
| `AWS_REGION` | Task definition `environment` of `llm-api`; required |
| `BEDROCK_MODEL_ID` | Task definition `environment` of `llm-api`; required |
| `LLM_API_RESOLV_CONF` | None: `dnsServers` is invalid on Fargate and no resolver file is mounted |
| `SANDBOX_NAME` | None |
| `SANDBOX_TEMPLATE` | None |
| `COMPOSE_PROFILES`, `LLM_UPSTREAM_INTERNAL`, `LLM_UPSTREAM_GATEWAY_MODE` | None: there is no dev mode on AWS |
| `LISTEN_ADDRESSES` | Leave unset (all addresses) |
| `MARIADB_ROOT_PASSWORD_FILE` (file `db_root_password`) | RDS keeps the master password in Secrets Manager. Only if the `db` image runs on AWS: task definition `secrets` as `MARIADB_ROOT_PASSWORD` |
| `MARIADB_ROOT_HOST` | None with RDS. Keep `localhost` if the `db` image runs on AWS |
| `AWS_ENDPOINT_URL_BEDROCK_RUNTIME` | Leave unset: the SDK uses the Amazon Bedrock Runtime endpoint of the region |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Leave unset: the task role supplies credentials. It allows `bedrock:InvokeModel` (and the streaming action if used) on the chosen model or inference profile; model access must be enabled |
| `AWS_EC2_METADATA_DISABLED` | Leave unset |
| `SERVICES`, `IOT_MTLS_ENABLED`, `DEV_MODE_CHECK` | None: the emulator is not deployed |

## Network

Names come from ECS Service Connect or Cloud Map. Each task uses `awsvpc` networking, and security groups replace the local networks. Unlike the local networks, they are directional.

| Allowed connection | Local networks | AWS security group rule |
|---|---|---|
| Users to web | `edge` (published port) | Load balancer to web 8080 |
| web to llm-api | `web_llm` | web to llm-api 8000 |
| web to website-api | `web_api` | web to website-api 8080 |
| web to db | `web_db` | web to db 3306 |
| llm-api to website-api | `llm_api` | llm-api to website-api 8080 |
| website-api to db | `api_db` | website-api to db 3306 |
| llm-api to Bedrock | `llm_upstream` | Egress through a VPC endpoint for Bedrock Runtime, or through NAT |

Give the other tasks only the outbound access the platform needs.

The local addresses (`P.1.10` to `P.7.14`, listed in [docker-local.md](docker-local.md)) and the `extra_hosts` names built from them have no AWS counterpart. The service names are provided by Service Connect or Cloud Map.

## Container configuration

| Local | AWS |
|---|---|
| `HEALTHCHECK` in the images | Repeat each command in the task definition `healthCheck` (below) |
| `restart`, `depends_on` | ECS replaces failed tasks; there is no start order across services |
| `read_only` | `readonlyRootFilesystem` |
| `cap_drop` | `linuxParameters.capabilities.drop` |
| `user` | The image user |
| tmpfs paths | Bind-mount volumes on the image `VOLUME` paths (Fargate has no `tmpfs`) |
| `mem_limit`, `cpus` | Task and container CPU and memory |
| `pids_limit` | No equivalent parameter; use the `nproc` setting of `ulimits` |
| `no-new-privileges` | Not available (`dockerSecurityOptions` is invalid). Exception covered by non-root users, no capabilities and isolation per task |
| Logs on standard output and error | `awslogs` log driver |

All service ports are above 1023, and no image needs a capability or host feature.

## Health check commands

| Image | Command (`CMD-SHELL`) |
|---|---|
| `web` | `kill -0 "$(cat /tmp/nginx.pid)" && kill -0 "$(cat /tmp/php-fpm.pid)" && test -S /tmp/php-fpm.sock && check-listening 8080` |
| `llm-api`, `website-api` | `kill -0 "$(cat /tmp/idle.pid)"` |
| `db` | `check-listening 3306` |
| `aws-emulator` | `check-listening 4566` (local only) |

A healthy task shows only that a process is running. The API tasks replace the start command and the health check.
