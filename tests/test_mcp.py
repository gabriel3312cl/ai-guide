from __future__ import annotations

import unittest

from mcp import Client

from ai_guide_mcp.server import mcp


class MCPProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_are_exposed_and_callable(self) -> None:
        async with Client(mcp) as client:
            discovered = await client.list_tools()
            names = {tool.name for tool in discovered.tools}
            self.assertEqual(
                names,
                {"search_library", "read_section", "list_library_books", "library_status"},
            )
            result = await client.call_tool("library_status", {})
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured_content["status"], "ok")

    async def test_search_and_section_resource(self) -> None:
        async with Client(mcp) as client:
            result = await client.call_tool(
                "search_library",
                {"query": "idempotency booking calendar timeout", "limit": 5, "mode": "hybrid"},
            )
            self.assertFalse(result.is_error)
            self.assertGreater(result.structured_content["count"], 0)

            resource = await client.read_resource("library://section/project-0003-agendamiento")
            self.assertTrue(resource.contents)
            self.assertIn("Agendamiento", resource.contents[0].text)


if __name__ == "__main__":
    unittest.main()
