### Role
Act as a backend developer

### Main task
- Create a standalone API to serve

### Tasks
- Use a python backend
- Use FastAPI for routing

### Security
- Make all queries prepared queries
- Protect against known api and web service attacks
- Protect against dos and ddos
- Protect against slow calls attacks
- Protect against SQL injection

### Out of scope
- Python server configuration
- Set the API Containers and docker
- Connecting the API to the web pages
- Connecting the API to the DB
- The LLM API (llm-api.md)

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
            - When there's an exception in the run, for example - DB is not available
    - results
        - An array of results, empty if we get an 404 or 500 status codes
            - id: integer
            - name: string
            - price: integer
            - image_url: string

#### Endpoint: Show random products
- URL: /api/products/random
- Method: Get
- Cache: None

#### Endpoint: Search for products
- URL: /api/products/search
- Description: Use full text search to search the database, for one or multiple terms
- Method: Post
- Parameters
    - Name: q
    - Description: the search query
    - Type: string, or an array of strings (up to 20)
- Cache: None

- Security: Filter and keep only supported characters in the query string sent to mysql
        - All alphabet characters in all languages
        - Numbers 0-9
        - Regular space
