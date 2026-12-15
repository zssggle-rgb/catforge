"""Loopback-only MCP adapter. Every process serves a single configured principal."""

from collections.abc import Callable
from contextlib import asynccontextmanager
from hmac import compare_digest

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from .brief import Presentation
from .categories import RoutingError
from .follow_up import personalize
from .impact_report import ChoiceReport, RankingReport

ENDPOINT = "/mcp/gtm"


class ReadOnlyEndpoint:
    def __init__(self, manager: StreamableHTTPSessionManager, token: str):
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ValueError("请配置独立服务凭据")
        self.expected = f"Bearer {token}".encode()
        self.manager = manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        values = Headers(scope=scope).getlist("authorization")
        if len(values) != 1 or not compare_digest(values[0].encode("latin1"), self.expected):
            await Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        await self.manager.handle_request(scope, receive, send)


def create_app(token: str, tool: types.Tool | None = None, execute: Callable[[dict], BaseModel] | None = None, *, workflows=None,
               check_current=None) -> Starlette:
    server = Server("catforge-gtm")
    registry = workflows or {}

    @server.list_tools()
    async def list_tools():
        return [spec for spec, _, _ in registry.values()] if registry else [tool]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict):
        if name not in registry and (registry or tool is None or name != tool.name):
            raise ValueError("未知工具")
        try:
            if registry:
                _, request, analyze = registry[name]
                query = request.model_validate(arguments)
                result = await run_in_threadpool(analyze, query)
                if isinstance(result, Presentation):
                    result = await personalize(server.request_context.session, result, query)
                await run_in_threadpool(check_current)
                return types.CallToolResult(
                    content=[types.TextContent(type="text", text=result.text())],
                    structuredContent=result.model_dump(mode="json", exclude_none=isinstance(
                        result, (ChoiceReport, RankingReport))))
            result = await run_in_threadpool(execute, arguments)
            return result.model_dump(mode="json", exclude_none=True)
        except RoutingError as exc:
            raise ValueError(str(exc)) from None
        except PermissionError:
            raise ValueError("请求超出授权范围") from None
        except Exception:
            # The SDK sends exception messages to the caller. Never expose paths, rows or tokens.
            raise ValueError("当前数据或参数不可用，请核对发布版本和请求") from None

    settings = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*"],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
    )
    # The initial report and later sampling requests share the negotiated client capabilities.
    manager = StreamableHTTPSessionManager(app=server, stateless=False, json_response=False,
                                           security_settings=settings)
    endpoint = ReadOnlyEndpoint(manager, token)

    @asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    # Keep the legacy URL as an alias without redirecting POSTs or creating a second session pool.
    routes = [Route(path, endpoint, methods=["POST", "GET", "DELETE"])
              for path in (ENDPOINT, ENDPOINT + "/ai")]
    return Starlette(routes=routes, lifespan=lifespan)
