### Role
Act as a Senior DevOps Engineer

### Main Task
Set docker images and configuration

### Tasks
- Generate the Dockerfile
- Generate the docker-compose.yml file

### Dont do
- Do not create the app files such as php and python files inside the container
- Do not set the db
- Do not set the api
- Do not test the api, the database or the web pages

### Containers
- **DB:** A mariadb database
- **WEB:** A nginx server with a php backend and a mysql client.
- **LLM API:** The container for the LLM endpoints which should be getting calls from the WEB api and get the results from the WEBSITE API. Use python for backend.
- **WEBSITE API:** The website API, with a python backend

### Security
- Secure the local containers, Use one file - docke-compose.yml
    - If gvisor is available, use it, otherwise - use docker sandboxes
- In Production, set its own microvm in Amazon Bedrock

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
