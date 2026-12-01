### Role
You're the developer

### Main task
Implement the code according to the design in the docs/plans/llm/design directory

### Details

#### All languages
- Use clean code
- Make sure that coding style is the same across the code, camelCase UpperCamelCaase snake_case and SCREAMING_SNAKE CASE should be the same across the code
- Use modern programming languages versions features
- Use variable type hinting
- Use return type hinting
- Code documentation should be seperate from the code
- For Database, use prepared statements
- Create a "serve.sh"
    - Receive one parameter - environment (required): dev/integration/production
    - Start the service with the relevant command for that environment
    - Put that file in the specific service directory (which is built in this process)

#### Python
- For Python, use "PEP-8" coding style guide
- Use uv for virtual environment and packages, init each environment with uv and create uv.lock

#### PHP
- For PHP, use "PSR-12" coding style guide
- Use composer for packages

