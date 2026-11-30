### Role
Act as a Senior DevOps Engineer

### Task
Generate a production-ready "Dockerfile" and "docker-compose.yml"

### Containers
- **DB:** A mariadb database
- **WEB:** A nginx server with a php backend and a mysql client.
- **LLM API:** The container for the LLM endpoints which should be getting calls from the WEB api and get the results from the WEBSITE API. Use python for backend.
- **WEBSITE API:** The website API

### Security
- Secure the local containers, use builtin microvm sandboxes
- Production will set it's own microvm in Amazon Bedrock

### Container Limitations
- DB: should only expose the mariadb port to other containers, not to the host machine
- WEB:  exposes a port to the host machine
- LLM API:  should expose itself the the WEB
- WEBSITE API:  exposes the port only to the other machines, not the host machine
- AWS EMULATOR: a machine that installs aws emulator to test bedrock api, only used in dev env

### Target production infrastructure
- Continaers should be close as possible Amazon Bedrock infrastructure, and deployed to aws

### Local infrastructure
- Use Fixed IP addresses

### Constraints
- We dont use Bedrock agentcore
