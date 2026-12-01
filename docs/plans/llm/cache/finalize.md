# Finalize planning decisions

| Question | Answer | Source |
| --- | --- | --- |
| Which pipeline mode? | User involved, ask only important questions. | User |
| May plain Compose use standard Docker without gVisor? | Yes. Keep the existing explicit sandboxed startup path where compatible. | User approved standard Docker. Planner assumed preservation of the explicit path. |
| Which catalog is available for verification? | The supplied local CSV exists, has a price column and is outside Git. | Repository inspection and DB planning cache |
| How should search use Claude? | Use the direct Claude API with key and model from `.env`. Use agentic RAG with the website search API as the retrieval tool. | User |
| What calls the catalog API? | The shop calls only the LLM API. The LLM API owns retrieval and supports direct Claude or an OpenAI-compatible endpoint. All other design proposals are approved. | User |
| When is the catalog imported? | A fresh database starts with an empty schema. The user loads the CSV explicitly using the import script. | User |
