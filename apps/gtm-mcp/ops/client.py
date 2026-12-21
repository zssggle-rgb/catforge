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
PERFORMANCE = "analyze_key_product_performance"
COMPARE = "compare_products"
MONITOR = "query_monitored_products"
PROFILE = "get_sku_profile"
BRAND = "get_brand_profile"
MARKET = "get_market_map"
MARKET_SIZE = "get_market_size"
CONSUMER_MAP = "get_consumer_map"
PRODUCT_VALUE = "get_product_value_map"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


async def request(url, token, arguments, verify=False, *, name=TOOL, verify_weekly=False, public=False):
    verify = verify or verify_weekly
    require(not verify or name == TOOL, "验证模式需要反查工具")
    checks = {}
    if verify:
        async with httpx.AsyncClient(trust_env=False) as unauthenticated:
            for auth in ("", "Bearer invalid"):
                denied = await unauthenticated.post(url, headers={"Authorization": auth} if auth else {})
                require(denied.status_code == 401, "未拒绝无效凭据")
        checks["invalid_auth"] = 401
    headers = {"Authorization": "Bearer " + token}
    async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=45) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, get_session_id):
            async with ClientSession(read, write) as session:
                info = await session.initialize()
                if verify:
                    require(get_session_id(), "统一入口未建立 MCP 会话")
                    checks["session"] = "established"
                listing = await session.list_tools()
                tools = [t.name for t in listing.tools]
                if verify and public:
                    require(tools == [TOOL, PERFORMANCE, COMPARE, MONITOR], "公网工具清单异常")
                if verify and MONITOR in tools:
                    overview = await session.call_tool(MONITOR, {})
                    require(not overview.isError and overview.structuredContent, "品类目录不可用")
                    categories = overview.structuredContent["categories"]
                    checks["categories"] = {}
                    for category in categories:
                        code = category["category_code"]
                        page = await session.call_tool(MONITOR, {"category_code": code, "limit": 1,
                                                                 "version": category["version"]})
                        item = page.structuredContent
                        require(not page.isError and item and item["categories"] == [category]
                                and item["matches"] == category["own_count"] + category["competitor_count"]
                                and item["products"], "品类快照不可用")
                        checks["categories"][code] = category["weekly_version"]
                require(name in tools, "当前授权服务未提供指定工具")
                result = await session.call_tool(name, arguments)
                require(not result.isError and result.structuredContent, "分析未返回结构化结果")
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
                    if verify_weekly:
                        require(data["matches"] and {PERFORMANCE, COMPARE} <= set(tools), "缺少联验对象或工具")
                    if data["matches"]:
                        own = data["matches"][0]["own"]["sku"]
                        narrow = await session.call_tool(TOOL, dict(base, own_skus=[own], view="both"))
                        reply = narrow.structuredContent
                        require(reply["coverage"]["own_count"] == 1 and reply["matches"] == [data["matches"][0]]
                                and not reply["uncovered_own"] and not reply["no_link_own"], "收窄查询范围异常")
                        checks["narrowed"] = reply
                        if verify_weekly:
                            one = await session.call_tool(PERFORMANCE, dict(own=own, version=data["version"]))
                            two = await session.call_tool(COMPARE, dict(base, own=own))
                            require(not one.isError and not two.isError, "单品或双品探测失败")
                            a, b = one.structuredContent, two.structuredContent
                            require(a["version"] == b["version"] == data["version"]
                                    and a["weekly_edition"] and a["weekly_edition"] == b["weekly_edition"]
                                    and a["own"] == b["own"] and a["own"]["identity"]["sku"] == own
                                    and b["other"]["identity"]["sku"] == target
                                    and any("growth_rate" in p for p in a["own"]["retail"]["totals"])
                                    and b["differences"], "三工具周成交核验失败")
                            checks["weekly_edition"] = a["weekly_edition"]
                return dict(protocol=info.protocolVersion, server=info.serverInfo.name, tools=tools,
                            request=dict(name=name, arguments=arguments), structuredContent=data, checks=checks,
                            text=result.content[0].text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("competitor", nargs="?", help="竞品完整型号或编码。只传 --own 时做单款分析")
    parser.add_argument("--own", help="我品完整型号或编码。与竞品同时传入时做双款对比")
    parser.add_argument("--profile", help="读取我品或竞品的单款画像，默认按完整型号查")
    parser.add_argument("--profile-type",
                        choices=["product_definition", "consumer_demand", "purchase_decision", "message_strategy",
                                 "campaign_plan", "content_script", "product_benchmark"],
                        help="配合 --profile 选择画像或传播方案")
    parser.add_argument("--conditions", type=json.loads, help="冰箱同档对照的安装条件 JSON 数组")
    parser.add_argument("--focus-need", help="配合传播方案传入本款 CI-04 选购问题编号")
    parser.add_argument("--campaign-brief", type=json.loads, metavar="JSON", help="宣传方案的目标与渠道资源")
    parser.add_argument("--script-brief", type=json.loads, metavar="JSON", help="脚本的渠道、客群及场景编号")
    parser.add_argument("--category", help="品类代码，例如 RANGE_HOOD、WASHER")
    category_tools = parser.add_mutually_exclusive_group()
    category_tools.add_argument("--market-map", metavar="JSON", type=json.loads,
                         help='配合 --category 查询品类市场地图，目录传 {}，筛选传工具参数')
    category_tools.add_argument("--market-size", metavar="JSON", type=json.loads,
                         help='配合 --category 查询市场容量和份额，传 {} 或指定条件')
    category_tools.add_argument("--brand-profile", metavar="JSON", type=json.loads,
                                help='配合 --category 查询品牌画像，传品牌登记名称等参数')
    category_tools.add_argument("--consumer-map", metavar="JSON", type=json.loads,
                         help='配合 --category 查询消费者洞察地图，传 {} 或指定需求分组')
    category_tools.add_argument("--product-value", metavar="JSON", type=json.loads,
                         help="配合 --category 查询产品价值或新品定义")
    parser.add_argument("--monitor", action="store_true", help="列出品类或按品类、机型查询监控池周成交")
    parser.add_argument("--channel", help="筛选周成交渠道或指定同档对照的已发布渠道")
    performance_views = parser.add_mutually_exclusive_group()
    performance_views.add_argument("--business-performance", action="store_true",
                                   help="配合 --own 查看单款长期量价、渠道和店铺报价")
    performance_views.add_argument("--diagnosis", action="store_true", help="配合 --own 查看单款经营诊断")
    performance_views.add_argument("--iteration-plan", action="store_true",
                                   help="配合 --own、竞品和 --channel 查看冰箱迭代方案")
    performance_views.add_argument("--price-adjustment", action="store_true", help="按 --own 和 --channel 试算调价情景")
    parser.add_argument("--sibling", help="在单款总览、诊断或调价中指定授权同门")
    parser.add_argument("--price-step-pct", help="调价案上下调试算幅度，缺省为 5%%")
    parser.add_argument("--report", action="store_true", help="打印中文简报和三组问答，省略技术回执")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--lookup", default="model", choices=["model", "sku"])
    parser.add_argument("--view", default="auto", choices=["auto", "choices", "rankings", "both"])
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--verify-weekly", action="store_true", help="核验三工具及正式周成交")
    options = parser.parse_args()
    category_tool, category_query = next(((name, args) for name, args in (
        (MARKET, options.market_map), (MARKET_SIZE, options.market_size),
        (CONSUMER_MAP, options.consumer_map), (PRODUCT_VALUE, options.product_value),
        (BRAND, options.brand_profile),
    ) if args is not None), (None, None))
    if category_query is not None and (not isinstance(category_query, dict) or not options.category
            or "category_code" in category_query or options.monitor or options.profile or options.competitor
            or options.own or options.verify or options.verify_weekly or options.channel or options.view != "auto"):
        parser.error("请单独指定 --category 和品类工具参数对象")
    if options.profile_type and not options.profile:
        parser.error("--profile-type 需要同时指定 --profile")
    benchmark = options.profile_type == "product_benchmark"
    if benchmark and not options.channel:
        parser.error("同档对照需要 --channel")
    if options.conditions is not None and (not (benchmark or options.iteration_plan) or not isinstance(options.conditions, list)):
        parser.error("--conditions 仅用于同档对照或产品迭代，须为 JSON 数组")
    if options.focus_need and options.profile_type not in ("message_strategy", "campaign_plan", "content_script"):
        parser.error("--focus-need 仅适用于传播方案")
    if options.campaign_brief is not None and (options.profile_type not in ("campaign_plan", "content_script")
                                               or not isinstance(options.campaign_brief, dict)):
        parser.error("宣传方案与内容脚本的 --campaign-brief 须为 JSON 对象")
    if options.script_brief is not None and (options.profile_type != "content_script"
                                             or not isinstance(options.script_brief, dict)):
        parser.error("--script-brief 仅适用于内容脚本，须为 JSON 对象")
    options.verify |= options.verify_weekly
    if options.verify and (options.lookup != "model" or options.view != "auto"):
        parser.error("验证模式要求完整型号及默认视图")
    if options.monitor and (options.verify or options.own or options.view != "auto"):
        parser.error("监控查询不接受本品分析或反查选项")
    if options.profile and (options.own or options.competitor or options.monitor or options.verify
                            or (options.channel and not benchmark) or options.view != "auto"):
        parser.error("画像只接受一个型号或编码，可指定品类和查找方式")
    if category_query is None and not options.profile and not options.monitor and not options.own and not options.competitor:
        parser.error("请指定竞品或通过 --own 指定我品")
    if options.own and (options.verify or options.view != "auto"):
        parser.error("选购视图和验证模式只适用于竞品反查")
    if options.business_performance and (not options.own or options.competitor):
        parser.error("单品量价视图需要单独指定 --own")
    if options.iteration_plan and not (options.own and options.competitor and options.channel):
        parser.error("产品迭代须指定 --own、竞品和 --channel")
    if options.price_adjustment and (not options.own or not options.channel):
        parser.error("调价案需要 --own 和 --channel")
    if options.price_step_pct and not options.price_adjustment:
        parser.error("--price-step-pct 用于调价案")
    if options.diagnosis and (not options.own or options.competitor):
        parser.error("单品诊断需要指定 --own")
    if options.sibling and (not options.own or options.business_performance
                            or (options.competitor and not options.price_adjustment)):
        parser.error("同门参数适用于单品总览、诊断或调价")
    if options.channel and not (options.own or options.monitor or benchmark):
        parser.error("筛选周成交需要指定我品")
    name = (COMPARE if options.competitor else PERFORMANCE) if options.own else TOOL
    args = {key: getattr(options, key) for key in ("own", "competitor", "lookup", "channel", "sibling")
            if getattr(options, key) is not None}
    if options.view != "auto":
        args["view"] = options.view
    if options.business_performance:
        args["view"] = "business_performance"
    if options.iteration_plan:
        args["view"] = "iteration_plan"
        if options.conditions is not None:
            args["conditions"] = options.conditions
    if options.diagnosis:
        args["view"] = "diagnosis"
    if options.price_adjustment:
        name = PERFORMANCE
        args["view"] = "price_adjustment"
        if options.price_step_pct:
            args["price_step_pct"] = options.price_step_pct
    if options.category:
        args["category_code"] = options.category
    if options.profile:
        name = PROFILE
        args["sku"] = options.profile
        if options.profile_type:
            args["profile_type"] = options.profile_type
        if options.conditions is not None:
            args["conditions"] = options.conditions
        if options.focus_need:
            args["focus_need"] = options.focus_need
        if options.campaign_brief is not None:
            args["campaign_brief"] = options.campaign_brief
        if options.script_brief is not None:
            args["script_brief"] = options.script_brief
    if category_query is not None:
        name = category_tool
        args = dict(category_code=options.category, **category_query)
    if options.monitor:
        name = MONITOR
        if options.competitor:
            args["product"] = args.pop("competitor")
    token = os.environ.get("CATFORGE_GTM_TOKEN")
    if not token and os.environ.get("CREDENTIALS_DIRECTORY"):
        token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "gtm-token").read_text().strip()
    if not token:
        parser.error("缺少客户端凭据")
    url = f"http://127.0.0.1:{options.port}/mcp/gtm"
    receipt = asyncio.run(request(url, token, args, options.verify, name=name, verify_weekly=options.verify_weekly,
                                  public=options.port == 8765))
    if options.report:
        if options.monitor:
            print(receipt["text"])
            return
        data = receipt["structuredContent"]
        print(receipt["text"] if data.get("report") else data["summary"])
        for i, item in enumerate(data.get("follow_ups", []), 1):
            print(f"\n{i}. {item['answer']}")
    else:
        print(json.dumps(receipt, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
