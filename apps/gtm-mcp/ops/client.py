"""Official Python MCP SDK over loopback TCP. Never print transport credentials."""

import argparse
import asyncio
import json
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

TOOL = "analyze_new_competitor_impact"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


async def request(url, token, arguments, verify=False):
    checks = {}
    if verify:
        async with httpx.AsyncClient(trust_env=False) as public:
            for auth in ("", "Bearer invalid"):
                denied = await public.post(url, headers={"Authorization": auth} if auth else {})
                require(denied.status_code == 401, "未拒绝无效凭据")
        checks["invalid_auth"] = 401
    headers = {"Authorization": "Bearer " + token}
    async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=45) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                info = await session.initialize()
                listing = await session.list_tools()
                tools = [t.name for t in listing.tools]
                require(TOOL in tools, "服务未提供竞品反查")
                result = await session.call_tool(TOOL, arguments)
                require(not result.isError and result.structuredContent, "反查未返回结构化结果")
                data = result.structuredContent
                if verify:
                    require(data["source"] == "published" and data.get("competitor")
                            and data.get("coverage") and data.get("edition"), "缺少发布图或完整型号")
                    target = data["competitor"]["sku"]
                    base = dict(competitor=target, version=data["version"])
                    again = await session.call_tool(TOOL, base)
                    require(again.structuredContent == data, "编码与型号默认查询不一致")
                    checks["sku_equals_model"] = True
                    for case, changes in {"invalid_version": {"version": "stale"},
                                          "outside_grant": {"own_skus": [target]}}.items():
                        bad = await session.call_tool(TOOL, {**base, **changes})
                        require(bad.isError and not bad.structuredContent, "版本或权限保护未生效")
                        checks[case] = "rejected"
                    unknown = await session.call_tool(TOOL, dict(base, competitor="__not_a_registered_sku__"))
                    require(unknown.structuredContent["status"] == "unavailable", "未知型号误命中")
                    checks["unknown_sku"] = "unavailable"
                    if data["matches"]:
                        own = data["matches"][0]["own"]["sku"]
                        narrow = await session.call_tool(TOOL, dict(base, own_skus=[own], view="both"))
                        reply = narrow.structuredContent
                        require(reply["coverage"]["own_count"] == 1 and reply["matches"] == [data["matches"][0]]
                                and not reply["uncovered_own"] and not reply["no_link_own"], "收窄查询范围异常")
                        checks["narrowed"] = reply
                return dict(protocol=info.protocolVersion, server=info.serverInfo.name, tools=tools,
                            request=dict(name=TOOL, arguments=arguments), structuredContent=data, checks=checks)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("competitor")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--lookup", default="model", choices=["model", "sku"])
    parser.add_argument("--view", default="auto", choices=["auto", "choices", "rankings", "both"])
    parser.add_argument("--verify", action="store_true")
    options = parser.parse_args()
    if options.verify and (options.lookup != "model" or options.view != "auto"):
        parser.error("验证模式要求完整型号及默认视图")
    args = dict(competitor=options.competitor, lookup=options.lookup)
    if options.view != "auto":
        args["view"] = options.view
    token = os.environ.get("CATFORGE_GTM_TOKEN")
    if not token and os.environ.get("CREDENTIALS_DIRECTORY"):
        token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "gtm-token").read_text().strip()
    if not token:
        parser.error("缺少客户端凭据")
    url = f"http://127.0.0.1:{options.port}/mcp/gtm"
    print(json.dumps(asyncio.run(request(url, token, args, options.verify)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
