"""Verify what the HTTPS client and the Feishu reader actually return, without sending messages."""
import asyncio
from pathlib import Path
from urllib.parse import urlparse

from tools.metric_graph.sources import require
from .admission import norm
from .sources import read


def expectation(base, entry, preferred=None):
    from catforge_gtm.category_pack import FilePin, bind
    pack = entry["pack"]
    path = Path(pack["path"])
    board = FilePin.model_validate(entry["board"]) if entry.get("board") else None
    snap = bind(base, path, pack["sha256"], board=board)
    tracking = read(board.path if board else path.with_name("peers.json"))["tracking"]
    if board:
        expected = {(s, r["sku"]): r["rank"] for s, rows in tracking["main"].items() for r in rows}
        require(expected == {key: pair.rank for key, pair in snap.rankings.pairs.items()}
                and expected.keys() == snap.choices.edges.keys(), "竞品正反向读回不一致")
    weeks = tracking["weeks"]
    grant = snap.catalog.grant
    require(snap.category_pack.edition == entry["edition"] and list(snap.category_pack.weeks) == weeks,
            "Reader bound to a different edition")
    candidates = {s: [r["sku"] for r in tracking["main"][s]] for s in sorted(grant.own)
                  if tracking["main"].get(s) and all(r["sku"] in grant.competitors for r in tracking["main"][s])}
    require(candidates, "No authorised main direction to verify")
    own = preferred if preferred in candidates else next(iter(candidates))
    ranks = candidates[own]
    require(all(snap.rankings.pairs[own, t].rank == i for i, t in enumerate(ranks, 1)),
            "Reader changed a rank")
    snap.check_current()
    return dict(version=snap.version, edition=entry["edition"], weeks=weeks,
                own=own, ranks=ranks, cards=len(snap.category_pack.cards))


def verify(expected, public, ranking, observation):
    week = expected["weeks"][-1]
    require(ranking["version"] == expected["version"], "Expert version not active")
    if public:
        evidence = [r for r in ranking["provenance"]["evidence"] if r["id"] == "CG"]
        require(ranking["schema_version"] == "1.3" and ranking["status"] in ("ok", "partial")
                and ranking["scope"]["weeks"] == expected["weeks"][-4:]
                and len(evidence) == 1 and expected["edition"] in evidence[0]["label"]
                and observation["version"] == expected["version"] and observation["scope"]["last_week"] == week,
                "Public graph or fact window mismatch")
        rows = ranking["data"]["relations"]["rankings"]
    else:
        data = ranking["record"]["category"]
        require(data["edition"] == expected["edition"] and data["weeks"] == expected["weeks"]
                and week in ranking["manager_report"] and observation["categories"][0]["weeks"][-1] == week,
                "Feishu expert or fact window mismatch")
        rows = data["relations"]["rankings"]
    require([(v["own_rank"], v["sku"]) for v in rows if v["own_rank"] is not None]
            == list(enumerate(expected["ranks"], 1)), "Returned ranking differs from the installed graph")


async def member(call, code, item, sku, identity, public):
    listed = await call("query_monitored_products", category_code=code, product=sku)
    rows = listed["data"] if public else listed
    role = "own" if identity["own"] else "competitor"
    brand = norm(identity["brand_name"])
    require(brand and rows["matches"] == 1 and rows["products"] and all(
            p["sku"] == sku and norm(p["brand"]) == brand and p["model"] == identity["model_name"]
            and p["in_pool"] is identity["in_pool"]
            and (p["role"] == role if public else p["own"] is identity["own"]) for p in rows["products"]),
            "Reader did not return the new identity or role")
    if public:
        result = await call("analyze_new_competitor_impact", category_code=code, view="rankings", **{role: sku})
        require(listed["version"] == item["version"] and listed["scope"]["last_week"] == item["weeks"][-1]
                and result["status"] in ("ok", "partial") and sku in {r["sku"] for r in result["subjects"]}
                and any(r["id"] == "CG" and item["edition"] in r["label"]
                        for r in result["provenance"]["evidence"]), "Public category identity mismatch")
    else:
        result = await call("get_sku_profile", category_code=code, sku=sku, profile_type="product_definition")
        category = result["record"]["category"]
        require(listed["categories"][0]["version"] == item["version"] and category["sku"] == sku
                and category["edition"] == item["edition"] and category["weeks"] == item["weeks"],
                "Feishu category identity mismatch")
    require(result["version"] == item["version"], "Product and release versions differ")


async def probe(endpoint, expected, public):
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    url = endpoint["url"]
    name = "public" if public else "feishu"
    parsed = urlparse(url)
    require(parsed.path == "/mcp/gtm" and (parsed.scheme == "https" if public else
            parsed.scheme == "http" and parsed.hostname == "127.0.0.1"), "Unexpected reader endpoint")
    async with httpx.AsyncClient(timeout=70, trust_env=False, follow_redirects=False) as client:
        require((await client.post(url)).status_code == 401, "Reader accepted anonymous access")
        client.headers["Authorization"] = "Bearer " + Path(endpoint["token"]).read_text().strip()
        if public:
            client.headers["CatForge-API-Version"] = "1.3"
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(*streams[:2]) as session:
                await session.initialize()

                async def call(tool, **kw):
                    if public:
                        kw["detail"] = "full"
                    elif tool == "get_sku_profile":
                        kw.update(compact=True, plan=True, prompt="请介绍这款的购买理由和卖点", with_evidence=True)
                    elif tool != "query_monitored_products":
                        kw.update(prompt="这款产品的主要竞品有哪些？" if "impact" in tool else "比较两款的主要购买理由和取舍",
                                  compact=True, plan=True, with_evidence=True)
                    result = await session.call_tool(tool, kw)
                    require(not result.isError and result.structuredContent, name + " failed " + tool)
                    return result.structuredContent

                for code, item in expected.items():
                    args = dict(category_code=code, own=item["own"])
                    ranking = await call("analyze_new_competitor_impact", **args, view="rankings")
                    observed = await call("query_monitored_products", category_code=code, limit=1)
                    verify(item, public, ranking, observed)
                    pair = await call("compare_products", **args, competitor=item["ranks"][0],
                                      view="competitive_comparison")
                    require(pair["version"] == item["version"] and item["edition"] in str(pair)
                            and (pair["status"] in ("ok", "partial") if public else pair["manager_report"]),
                            name + " comparison mismatch")
                    for sku, identity in item.get("members", {}).items():
                        await member(call, code, item, sku, identity, public)
    return dict(reader=name, verified=sorted(expected), anonymous=401)


async def both(endpoints, expected):
    return await asyncio.gather(*(probe(endpoints[k], expected, k == "public") for k in ("public", "feishu")))
