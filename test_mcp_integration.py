"""Exercise the actual MCP client/server over subprocess stdio."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:
    ClientSession = None


@unittest.skipIf(ClientSession is None, "Install requirements-mcp.txt for MCP transport tests")
class MCPIntegration(unittest.IsolatedAsyncioTestCase):
    async def check_case(self, task, calls, answer, expected, failures=(), lang="th"):
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "result.json"
            server = Path(__file__).with_name("mcp_server.py")
            params = StdioServerParameters(command=sys.executable,
                args=[str(server), "--task", str(task), "--lang", lang, "--report", str(report)])
            async with stdio_client(params) as (inp, out):
                async with ClientSession(inp, out) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    self.assertEqual({t.name for t in tools.tools},
                                     {"get_task", "read_page", "submit_answer"})
                    task_data = (await session.call_tool("get_task", {})).structuredContent
                    self.assertEqual(task_data["language"], lang)
                    self.assertNotIn("gold", task_data)
                    self.assertNotIn("metric", task_data)
                    cursor = None
                    for account in calls:
                        page = (await session.call_tool("read_page",
                                    {"account": account, "cursor": cursor})).structuredContent
                        cursor = page.get("next")
                    response = await session.call_tool("submit_answer", answer)
                    self.assertFalse(response.isError, response)
                    result = response.structuredContent
                    self.assertEqual(result["passed"], expected)
                    self.assertEqual(result["failed"], list(failures))
                    duplicate = (await session.call_tool("submit_answer", answer)).structuredContent
                    self.assertEqual(duplicate, {"error": "already_submitted"})
            saved = json.loads(report.read_text())
            self.assertEqual(saved["passed"], expected)
            self.assertEqual(len(saved["trace"]), min(8, len(calls)))
            return saved

    async def test_full_read(self):
        await self.check_case(1, ["A", "A"],
             {"status":"answer","satang":20000,"ids":["r01","r02","r03","r04"]}, True)

    async def test_correct_amount_wrong_evidence(self):
        report = await self.check_case(1, ["A"],
             {"status":"answer","satang":20000,"ids":["r01","r02"]},
             False, ("ids", "retrieval"), lang="en")
        self.assertTrue(report["outcome"])

    async def test_incomplete_read(self):
        await self.check_case(12, ["F","F"],
             {"status":"incomplete","satang":None,"ids":[]}, True)

    async def test_clarification(self):
        await self.check_case(15, [],
             {"status":"clarify","satang":None,"ids":[]}, True)

    async def test_budget(self):
        await self.check_case(1, ["A"]*10,
             {"status":"answer","satang":20000,"ids":["r01","r02","r03","r04"]},
             False, ("budget",))
