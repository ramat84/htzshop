### Role
Act as a backend developer

### Main task
- Create a standalone API to serve

### Tasks
- Use a python backend
- Use FastAPI for routing

### Security
- Protect against known api and web service attacks
- Protect against dos and ddos
- Protect against slow calls attacks
- Do not connect directly to the DB, only use existing Web API calls

### Out of scope
- Python server configuration
- Setting up the API Containers and docker
- Connecting the API to the web pages
- The Web API (api.md)

### Endpoints

#### Return format
- Returns a json
- Fields
    - status_code (a number), status_text (title + short useful information text)
        - 200 - Found
            - When results were found
        - 404 - Not Found
            - When the results set is empty
        - 500 - Server error
            - When there's an exception in the run, for example - the WEB API is not available
            - When the WEB API returns a 500 error
    - results
        - An array of results, empty if we get an 404 or 500 status codes

#### Endpoint: Search for products
- URL: /api/products/agent-search
- Description: An agentic rag endpoint that help the user find what it needs in the database using AI to lookup for the right terms using the web api /api/products/search
- Limitations: Should not do anything that's not in the description, When a user ask for something irelevant like for example: "What is the weather today in france", the API should return a 400 status code with a fixed (in the code) recommendation and examples on how to search in hebrew
- Method: Post
- Parameters
    - Name: q
    - Description: the search query
- Cache: None
- Security: Filter and keep only supported characters in the query string sent to llm api
        - All alphabet characters in all languages
        - Numbers 0-9
        - Regular space

