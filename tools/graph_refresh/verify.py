"""Live acceptance via the normal MCP reader. No diagnostic endpoint or new grant."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from tools.metric_graph.sources import require
from .engine import bundle, digest
from .sources import read

MONITOR = "query_monitored_products"
SINGLE = "analyze_key_product_performance"
PAIR = "compare_products"
IMPACT = "analyze_new_competitor_impact"


def number(value):
    return Decimal(str(value)) if value is not None else None


def mean(q, a):
    return (a / q).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if q else None


def expected(raw):
    cells = {}
    totals = defaultdict(lambda: [Decimal(0), Decimal(0), 0])
    for r in raw["nodes"]:
        d = r["data"]
        key = d["model_code"], d["channel"], d["period_label"]
        require(key not in cells, "Duplicate projected result")
        q, a = number(d["quantity_units"]), number(d["amount_cny"])
        cells[key] = q, a, mean(q, a), [r["id"]]
        agg = totals[key[1:]]
        agg[0] += q
        agg[1] += a
        agg[2] += 1
    return cells, totals


def has_direction(match, key):
    """MCP omits null fields on a one-way relation. Verify every declared edge."""
    present = bool(match.get(key))
    if "direction" in match:
        direction = match["direction"]
        require(direction in ("mutual", "own_to_competitor", "competitor_to_own")
                and present == (direction in (key, "mutual")), "Inconsistent declared direction")
    return present


async def check(info, root, query):
    raw = read(root / "metric-weekly.json")
    require(info["weekly_version"] == raw["edition"]["version"] and info["weeks"] == raw["edition"]["weeks"]
            and digest(root / "release.json") == info["version"], "MCP edition mismatch")
    data, totals = expected(raw)
    members = {r["model_code"]: r for r in raw["roster"]}
    require(len(members) == info["own_count"] + info["competitor_count"], "MCP scope mismatch")
    seen, skus = set(), set()
    offset = 0
    base = dict(category_code=info["category_code"], version=info["version"])
    while offset is not None:
        page = await query(MONITOR, **base, offset=offset, limit=40)
        require(page["categories"] == [info] and page["matches"] == len(members), "Unstable pagination")
        if not offset:
            require({(r["channel"], r["week"]) for r in page["observations"]} == totals.keys(),
                    "Aggregate coverage mismatch")
            for row in page["observations"]:
                q, a, n = totals[row["channel"], row["week"]]
                require((number(row["units"]), number(row["revenue"]), number(row["weighted_price"]),
                         row["reported_skus"], row["amount_skus"]) == (q, a, mean(q, a), n, n),
                        "Incorrect weekly aggregate")
        for item in page["products"]:
            sku = item["sku"]
            require(sku not in skus and sku in members and item["own"] == members[sku]["own"]
                    and item["in_pool"] == members[sku]["in_pool"], "Unexpected member")
            skus.add(sku)
            for channel, points in item["channels"].items():
                for p in points:
                    key = sku, channel, p["week"]
                    require(key not in seen and data[key] == (number(p["units"]), number(p["revenue"]),
                            number(p["average_cny"]), p["evidence_ids"]), "Incorrect weekly detail")
                    seen.add(key)
        nxt = page.get("next_offset")
        require(nxt is None or offset < nxt <= len(members), "Invalid page cursor")
        offset = nxt
    require(seen == data.keys() and skus == members.keys(), "Incomplete MCP projection")
    graph = read(root / "own-choices.json")
    edges = graph["edges"]
    if "peer_increment" in graph:
        expected_peers = graph["peer_increment"]["index"]["outgoing"]
        release = read(root / "release.json")
        moved = set(release.get("supplemental_pool_own", []))
        require(set(expected_peers) == set(release.get("supplemental_competitors", [])) | moved
                and moved == {sku for sku in expected_peers if members[sku]["own"]},
                "Changed peer scope")
        for anchor, peers in expected_peers.items():
            if anchor in moved:
                report = await query(SINGLE, **base, own=anchor)
                require(report["own"]["identity"]["sku"] == anchor
                        and [e["peer"] for e in report["alternatives"] if e["anchor"] == anchor] == peers,
                        "Incomplete reclassified own projection")
                continue
            report = await query(IMPACT, **base, competitor=anchor, view="choices")
            require(report["competitor"]["sku"] == anchor and
                    [e["peer"] for e in report["alternatives"] if e["anchor"] == anchor] == peers
                    and {m["own"]["sku"] for m in report["matches"] if has_direction(m, "competitor_to_own")}
                    == {p for p in peers if members[p]["own"]}, "Incomplete peer projection")
    by = defaultdict(set)
    for s, channel, w in seen:
        by[s].add((channel, w))
    a, b = max(((r["anchor"], r["peer"]) for r in edges), key=lambda pair: len(by[pair[0]] & by[pair[1]]))
    one = await query(SINGLE, **base, own=a)
    two = await query(PAIR, **base, own=a, competitor=b)
    reverse = await query(IMPACT, **base, competitor=b, own_skus=[a], view="choices")
    require(one["own"]["identity"]["sku"] == a and two["other"]["identity"]["sku"] == b and
            one["own"]["retail"]["channels"] == two["own"]["retail"]["channels"] and
            len(two["differences"]) == len(by[a] & by[b]) > 0 and
            any(i["own"]["sku"] == a and has_direction(i, "own_to_competitor") for i in reverse["matches"]),
            "Consumer report mismatch")
    return dict(skus=len(skus), cells=len(seen), totals=len(totals), edges=len(edges),
                weekly=info["weekly_version"], through=info["weeks"][-1])


async def probe(site):
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    url = site["endpoint"]
    active = Path(site["app"]) / "active"
    initial = active.resolve(strict=True)
    result = {}
    async with httpx.AsyncClient(timeout=120, trust_env=False, follow_redirects=False) as http:
        require((await http.post(url)).status_code == 401, "Unauthenticated request accepted")
        http.headers["Authorization"] = "Bearer " + Path(site["token"]).read_text().strip()
        async with streamable_http_client(url, http_client=http) as streams:
            async with ClientSession(*streams[:2]) as session:
                await session.initialize()
                async def query(tool, **args):
                    reply = await session.call_tool(tool, args)
                    require(not reply.isError and reply.structuredContent, "Failed MCP check " + tool)
                    return reply.structuredContent
                categories = (await query(MONITOR))["categories"]
                require({r["category_code"] for r in categories} == site["markets"].keys(), "Category mismatch")
                for info in categories:
                    code = info["category_code"]
                    result[code] = await check(info, bundle(site, code), query)
                    bad = await session.call_tool(MONITOR, dict(category_code=code, version="0" * 64, limit=1))
                    require(bad.isError and not bad.structuredContent, "Stale version accepted")
    require(active.resolve() == initial, "MCP changed during verification")
    return result
