### Role
Act as a backend developer

### Main Task
- Optimize search for faster and better results using new DB fields
- The new fields will be populated using a new script in scripts/optimize.sh, which will use the AI to update rows with the data
- Update the Web API to use these fields, but keep it using the same logic, dont open these fields to the LLM api
- Use the openai API configuration in the dot-env file (.env)
- Allow to pass a "--parallel" parameter with a number parameter which will run mutiple update processes asynced

### Tasks
- Add a keywords field
    - Should contain english and hebrew keywords that is related to the product, and can speed up the llm api search calls

- Add an english description
    - Should allow to improve the search for english terms


### Limitations
- Update 1000 rows each time, use a loop until theres no rows to update
- Each Update should not lock the updated DB rows for more than 100ms
- Dont lock the whole db while updating the rows
