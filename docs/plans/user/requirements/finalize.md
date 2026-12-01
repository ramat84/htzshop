### Role
Act as a backend developer, and devops expert

### Main task
Get everything working together, it should serve the purpose of the product described here docs/plans/user/product.md

### Tasks
- Finish docker setup, the goal is that on "docker compose build" and "docker compose up", the system should work out of the box
- Each service should live in it's container (but also keep the ability to run outside of the container)
- Remove mock data (that is not used for tests), and example DB, and use the real DB container
- Configuration should be loaded using dot-env (.env) file which should be ignored by git, put an env.example file with all of the dot-env variables, such as claude api configuration

### Parts
- api: The web api endpoint
- db: The database
- docker: The docker configuration
- llm-api: The LLM api endpoint
- shop: The user facing system

### Tests
- Update tests to match the final version of the system

### Limitations
- Make it a priority to do small changes to the existing parts rather than big ones
- Work on each part in a subagent, one subagent at a time, when finished with all parts, then do the overall changes need to connect them together
