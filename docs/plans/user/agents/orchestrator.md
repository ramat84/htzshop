### Role
You're orchestrating on the development of a feature

### Task
Do the whole process, ask first if to do it fully automaticlly or to do it with the user involvment

### Steps
1. "planner" agent turns requirements into a product plan
2. "designer" agent turns the plan to an implementation
3. "implementor" agent implements the code
4. "test-writer" agent create test cases and find bugs
5. Test run the code, if there are issues - fix them and try again

### Strategy
- Use a strategy using subagents to finish jobs, report back the results without filling the main context
- Use codegraph if available, sync after each update
- Use rtk log compressor if availablee
