"""Versioned public surface. Each contract has its own authenticated MCP sessions."""
from contextlib import AsyncExitStack, asynccontextmanager

from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.routing import Route

from .public_legacy import legacy
from .transport import ENDPOINT, create_app


def public_application(snapshots, token, *, developer_grant=None, enable_experts=True):
    def check():
        for snapshot in snapshots.values():
            snapshot.check_current()

    def build(registry, finish=None):
        return create_app(token, workflows=registry, check_current=check,
                          developer_grant=developer_grant, finish=finish)

    versions = {"1.2": build(legacy(snapshots))}
    if enable_experts:
        from .public_experts import finish, workflows
        versions["1.3"] = build(workflows(snapshots, token), finish)

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            for child in versions.values():
                await stack.enter_async_context(child.router.lifespan_context(child))
            yield

    class Dispatch:
        async def __call__(self, scope, receive, send):
            values = Headers(scope=scope).getlist("catforge-api-version") or ["1.2"]
            if len(values) != 1 or values[0] not in versions:
                return await Response("Unsupported CatForge-API-Version", status_code=400)(scope, receive, send)
            await versions[values[0]](scope, receive, send)

    routes = [Route(path, Dispatch(), methods=["POST", "GET", "DELETE"])
              for path in (ENDPOINT, ENDPOINT + "/ai")]
    return Starlette(routes=routes, lifespan=lifespan)
