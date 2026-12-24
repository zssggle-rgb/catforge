"""CI-only compatibility test of the upstream server on in-memory synthetic inputs."""

import asyncio
import json
import tempfile
from decimal import Decimal
from pathlib import Path

import httpx
from catforge_gtm.catalog import Weekly
from catforge_gtm.cli import application
from catforge_gtm.sample import sample
from catforge_gtm.transport import ENDPOINT
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .package import compile_files, verify, write_package
from .sources import configuration, identities, read_extract, require
from .test_sources import example, save_input
from .weekly import observations

REVISION = "816856f975b9f995e1241253a7efc2a0c37a8263"
CHANNEL = "平台电商"
IMPACT = "analyze_new_competitor_impact"
SINGLE = "analyze_key_product_performance"
PAIR = "compare_products"


async def capture(snapshot, digest):
    app = application(snapshot, "fixture")
    url = "http://127.0.0.1:8765" + ENDPOINT
    requests = {IMPACT: {"competitor": "X"}, SINGLE: {"own": "A", "channel": CHANNEL},
                PAIR: {"own": "A", "competitor": "X", "channel": CHANNEL}}
    results = {}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     headers={"Authorization": "Bearer fixture"}) as http:
            async with streamable_http_client(url, http_client=http) as (reader, writer, _):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    tools = [t.model_dump(mode="json", by_alias=True, exclude_none=True)
                             for t in (await session.list_tools()).tools]
                    for name, params in requests.items():
                        reply = await session.call_tool(name, params)
                        require(not reply.isError and reply.structuredContent, "Failed SDK call " + name)
                        results[name] = reply.structuredContent
    return dict(tools=tools, results=results, input_sha256=digest, scope=results[SINGLE]["scope"],
                version=snapshot.version, source="sample", revision=REVISION)


def acceptance(results, tools):
    refs = {r["name"]: r for r in tools}
    for name in (IMPACT, SINGLE, PAIR):
        require(refs[name]["status"] == "sample_checked", "No checked response for " + name)
        for code, output in refs[name]["outputs"].items():
            require(output["status"] == "sample_checked", f"Missing path: {name}/{code} {output}")
    require("comparisons" in refs[IMPACT]["checked_fields"], "No ranking evidence")
    left = results[SINGLE]["own"]["retail"]["channels"][CHANNEL]
    pair = results[PAIR]
    right = pair["other"]["retail"]["channels"][CHANNEL]
    require(left == pair["own"]["retail"]["channels"][CHANNEL], "Single and pair reports disagree")
    require([p["week"] for p in left] == [p["week"] for p in right] == ["26W01", "26W02"], "Wrong weeks")
    a, x = left[-1], right[-1]
    diff = pair["differences"][-1]
    require((diff["week"], diff["channel"]) == ("26W02", CHANNEL), "Wrong difference key")
    cases = {
        "A02": ([a["units"]], [14]),
        "A03": ([a["revenue"]], [42000]),
        "A04": ([a["average_cny"]], [3000]),
        "A05": ([a["change_units"], a["growth_rate"], x["growth_rate"]], [4, 40, Decimal("-7.69")]),
        "8A07": ([a["units"], x["units"], x["revenue"], x["average_cny"], diff["own_minus_other_units"]],
                  [14, 12, 38400, 3200, 2]),
        "8C03": ([diff["other_minus_own_cny"]], [200]),
        "unlisted_channel_question": ([a["change_units"], x["change_units"], diff["other_minus_own_cny"]],
                                      [4, -1, 200]),
    }
    for name, (actual, expected) in cases.items():
        require(list(map(Decimal, actual)) == expected, "Unexpected output in " + name)
    require(all(not refs[t]["outputs"]["unit_change"]["missing_components"] for t in (SINGLE, PAIR)), "A05 scope")
    return {k: dict(expected=list(map(str, v)), actual=a, status="matched")
            for k, (a, v) in cases.items()}


async def run(folder):
    cfg = configuration("REFRIGERATOR")
    snapshot = sample()
    cfg.facts["project_id"] = snapshot.scope.project_id
    rows = example(cfg)
    for item in rows:
        if item["kind"] in ("scope", "attributes"):
            product = snapshot.catalog.view(item["row"]["model_code"])
            item["row"].update(model_name=product.model, brand_name=product.brand)
    save_input(folder / "input", rows)
    frozen = read_extract(folder / "input", cfg)
    _, ledger, _ = observations(cfg, frozen, identities(frozen))
    for sku in ("A", "X"):
        snapshot.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=r["week"], channel=r["channel"], quantity=r["units"], amount=r["revenue"],
                   source="sample", evidence_id=r["evidence_id"]) for r in ledger if r["sku"] == sku)
    receipt = await capture(snapshot, frozen.digest)
    files = compile_files(cfg, frozen, receipt)
    write_package(folder / "review", files)
    manifest, *_ = verify(folder / "review", cfg, frozen, receipt)
    tools = json.loads(files["tools.json"])
    cases = acceptance(receipt["results"], tools)
    return dict(source="sample", revision=REVISION, batch=manifest["batch_id"], cases=cases,
                missing=[], checked_tools=[t["name"] for t in tools])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(asyncio.run(run(Path(tmp))), sort_keys=True))
