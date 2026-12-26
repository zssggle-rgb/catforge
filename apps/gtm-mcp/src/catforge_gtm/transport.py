"""Loopback-only MCP adapter. Credentials share the data grant, never session state."""

import hashlib
import re
from collections.abc import Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import datetime, timezone
from hmac import compare_digest
from pathlib import Path

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import AwareDatetime, BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from .brief import Presentation
from .catalog import Digest, Record
from .categories import RoutingError
from .follow_up import personalize
from .impact_report import ChoiceReport, RankingReport
from .manager_brief import Delivery

ENDPOINT = "/mcp/gtm"


class DeveloperGrant(Record):
    token_sha256: Digest
    expires_at: AwareDatetime


def _developer_allowed(path: Path, authorization: bytes) -> bool:
    match = re.fullmatch(rb"Bearer (gtm_dev_[A-Za-z0-9_-]{43})", authorization)
    if not match:
        return False
    try:
        # Re-read the root-managed grant on each request so revocation needs no restart.
        grant = DeveloperGrant.model_validate_json(path.read_bytes())
    except (OSError, ValidationError):
        return False
    return (datetime.now(timezone.utc) < grant.expires_at
            and compare_digest(hashlib.sha256(match[1]).hexdigest(), grant.token_sha256))


class ReadOnlyEndpoint:
    def __init__(self, manager: StreamableHTTPSessionManager, token: str,
                 developer: tuple[Path, StreamableHTTPSessionManager] | None = None):
        if not token or not token.isascii() or not token.isprintable() or " " in token:
            raise ValueError("请配置独立服务凭据")
        self.expected = f"Bearer {token}".encode()
        self.manager = manager
        self.developer = developer

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        values = Headers(scope=scope).getlist("authorization")
        if len(values) == 1:
            value = values[0].encode("latin1")
            if compare_digest(value, self.expected):
                return await self.manager.handle_request(scope, receive, send)
            if self.developer and value.startswith(b"Bearer gtm_dev_"):
                path, manager = self.developer
                if await run_in_threadpool(_developer_allowed, path, value):
                    return await manager.handle_request(scope, receive, send)
        await Response(status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)


def create_app(token: str, tool: types.Tool | None = None, execute: Callable[[dict], BaseModel] | None = None, *, workflows=None,
               check_current=None, developer_grant: Path | None = None, finish=None, private_meta=None) -> Starlette:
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
                try:
                    query = request.model_validate(arguments)
                except ValidationError:
                    if arguments.get("offset") and not arguments.get("version"):
                        raise RoutingError("翻页请沿用上一页 version、原渠道与筛选条件，offset 取 next_offset。") from None
                    if arguments.get("view") == "size" and arguments.get("brand") and arguments.get("dimension") == "sku":
                        raise RoutingError("品牌贡献请用 view=brand_performance 并删除 dimension。单品请用经营诊断。") from None
                    raise
                result = await run_in_threadpool(analyze, query)
                if finish is not None:
                    response = await finish(server.request_context, result, query)
                    await run_in_threadpool(check_current)
                    return response
                if isinstance(result, Delivery):
                    full = await personalize(server.request_context.session, result.original, query)
                    result = result.brief(full)
                elif isinstance(result, Presentation):
                    result = await personalize(server.request_context.session, result, query)
                meta = await run_in_threadpool(private_meta, result) if private_meta else None
                await run_in_threadpool(check_current)
                return types.CallToolResult(
                    _meta=meta,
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
    def session_pool():
        return StreamableHTTPSessionManager(app=server, stateless=False, json_response=False,
                                            security_settings=settings)

    manager = session_pool()
    developer = (developer_grant, session_pool()) if developer_grant is not None else None
    endpoint = ReadOnlyEndpoint(manager, token, developer)

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(manager.run())
            if developer:
                await stack.enter_async_context(developer[1].run())
            yield

    # Keep the legacy URL as an alias without redirecting POSTs or creating a second session pool.
    routes = [Route(path, endpoint, methods=["POST", "GET", "DELETE"])
              for path in (ENDPOINT, ENDPOINT + "/ai")]
    return Starlette(routes=routes, lifespan=lifespan)
