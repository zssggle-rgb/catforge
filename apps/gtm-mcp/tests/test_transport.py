import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel

from catforge_gtm.transport import ENDPOINT, create_app

URL = "http://127.0.0.1:8765" + ENDPOINT


@asynccontextmanager
async def client(app):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), headers={"Authorization": "Bearer fixture"}
        ) as http:
            async with streamable_http_client(URL, http_client=http) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    yield session


class Echo(BaseModel):
    text: str


TOOL = types.Tool(name="echo", inputSchema=Echo.model_json_schema(), outputSchema=Echo.model_json_schema())


def test_transport():
    def execute(args):
        if args["text"] == "fail":
            raise OSError("/sensitive/path")
        return Echo(**args)

    async def run():
        app = create_app("fixture", TOOL, execute)
        async with client(app) as session:
            assert (await session.list_tools()).tools == [TOOL]
            assert (await session.call_tool("echo", {"text": "ok"})).structuredContent == {"text": "ok"}
            for name, args in [("other", {}), ("echo", {}), ("echo", {"text": "fail"})]:
                reply = await session.call_tool(name, args)
                assert reply.isError and "sensitive" not in str(reply)

    asyncio.run(run())


@pytest.mark.parametrize("url", [URL, URL + "/ai"])
def test_authorization(url):
    with pytest.raises(ValueError):
        create_app("", TOOL, Echo.model_validate)

    async def run():
        app = create_app("fixture", TOOL, Echo.model_validate)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
            auth = ("authorization", "Bearer fixture")
            for headers in ([], [auth, auth], [("authorization", "Bearer other")]):
                assert (await http.post(url, headers=headers)).status_code == 401

    asyncio.run(run())
