"""Optional integration. python -B -X utf8 -m tests.sdk_stdio <python-with-mcp>"""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys


async def probe():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = {k: v for k, v in os.environ.items() if k.startswith("ONTOVINE_")}
    process = StdioServerParameters(command=sys.executable, args=["-B", "-X", "utf8", "-m", "ontovine.mcp_server"],
                                    env=env, cwd=Path(__file__).resolve().parents[1] / "sdk" / "python")
    async with stdio_client(process) as (reader, writer), ClientSession(reader, writer) as session:
        info = await session.initialize()
        assert info.serverInfo.name == "OntoVine"
        tools = (await session.list_tools()).tools
        assert {t.name for t in tools} == {"ask", "calculation", "calculations", "excerpt"}
        for tool in tools:
            assert tool.annotations.readOnlyHint
            assert not {"url", "host", "user", "project", "password", "port", "token"} & tool.inputSchema["properties"].keys()

        async def read(name, **data):
            reply = await session.call_tool(name, data)
            assert not reply.isError, name
            result = reply.structuredContent or json.loads(reply.content[0].text)
            assert env["ONTOVINE_PASSWORD"] not in str(result)
            return result

        assert (await read("ask", question="未登记问题"))["status"] == "no_evidence"
        records = (await read("calculations"))["records"]
        assert len(records) == 2
        item = await read("calculation", record_id=records[0]["id"])
        assert item["kind"] == "citation" and "0.3" in item["answer"]
        code = next(s["code"] for s in item["sources"] if s["role"] == "card")
        excerpt = await read("excerpt", code=code, version=1, first=3, last=3)
        assert len(excerpt["lines"]) == 1 and "圆柱" in excerpt["lines"][0]
        denied = await session.call_tool("excerpt", dict(code=code, version=2, first=1, last=1))
        assert denied.isError and env["ONTOVINE_PASSWORD"] not in str(denied)
        print("MCP stdio initialized. Four read-only tools succeeded. Unavailable source version rejected.")


def run(executable):
    from tests.test_sdk import Client, seed, workspace
    with workspace() as (_, server, credentials):
        Client(**credentials)
        seed(server)
        # Pass ephemeral test credentials only to this child and its stdio server.
        env = {k: v for k, v in os.environ.items() if k in
               ("PATH", "SystemRoot", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA")}
        env.update({"ONTOVINE_" + k.upper(): str(v) for k, v in credentials.items()})
        subprocess.run([executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--probe"],
                       env=env, check=True, timeout=60)


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        asyncio.run(probe())
    else:
        run(sys.argv[1] if len(sys.argv) == 2 else sys.executable)
