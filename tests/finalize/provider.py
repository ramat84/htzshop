import json
import os

from llm_api.app import create_app
from llm_api.llm import ContentBlock, LlmAnswer, Message, ToolSpec
from llm_api.settings import load_settings


class CatalogProvider:
    def has_free_worker(self) -> bool:
        return True

    def close(self) -> None:
        pass

    async def converse(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LlmAnswer:
        query = json.loads(messages[0]["content"][0]["text"])["shopper_query"]
        if len(messages) == 1:
            terms = ["unmatched"] if query == "a gift for a cook" else ["טוסטר"]
            return self.tool("search_products", {"terms": terms}, "first")
        evidence = messages[-1]["content"][0]["toolResult"]["content"][0]["json"]
        if not evidence["products"] and len(messages) == 3:
            return self.tool("search_products", {"terms": ["טוסטר"]}, "refined")
        if not evidence["products"]:
            raise AssertionError("Expected catalog evidence after retrieval")
        candidate = evidence["products"][0]
        return self.tool("select_products", {"product_ids": [str(candidate["id"]), "99"]}, "pick")

    @staticmethod
    def tool(name: str, arguments: dict[str, list[str]], use_id: str) -> LlmAnswer:
        part: ContentBlock = {"toolUse": {"toolUseId": use_id, "name": name, "input": arguments}}
        return LlmAnswer("tool_use", [part])


def create():
    return create_app(load_settings(os.environ), llm=CatalogProvider())
