import asyncio
from dataclasses import replace

from jsonschema import validate

from catforge_gtm.catalog import Weekly
from catforge_gtm.cli import TOOL, application
from catforge_gtm.impact_report import ImpactRequest, explain_impact
from catforge_gtm.retail import WeeklyEdition
from catforge_gtm.sample import sample
from test_transport import client


def test_pressure_requires_three_latest_consecutive_weeks():
    release = sample()
    weeks = tuple(f"26W{i:02d}" for i in range(1, 5))
    edition = WeeklyEdition(version="1" * 64, weeks=weeks, release_sha256="2" * 64,
                            weekly_sha256="3" * 64, input_sha256="4" * 64)
    release = replace(release, weekly_edition=edition)
    for sku, quantities, prices in (("A", [10] * 4, [100] * 4), ("X", [8, 9, 10, 11], [120, 110, 100, 90])):
        release.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=week, channel="电商", quantity=qty, amount=qty * price, source="测试",
                   evidence_id=f"{sku}:{week}") for week, qty, price in zip(weeks, quantities, prices, strict=True))
    args = dict(competitor="X", own_skus=["A"], view="dynamics")

    async def run():
        async with client(application(release, "fixture")) as session:
            visible = await session.call_tool(TOOL.name, args)
            assert not visible.isError, visible.content
            data = visible.structuredContent
            validate(data, TOOL.outputSchema)
            row, = data["products"]
            assert not row["matches_choices"] and row["matches_rankings"]
            assert row["channels"]["电商"]["pressure"] == "watch"
            assert row["channels"]["电商"]["share_drift"] == "unavailable"
            denied = await session.call_tool(TOOL.name, dict(own="A", view="dynamics"))
            assert denied.isError and not denied.structuredContent
            q = data["follow_ups"][0]
            follow = await session.call_tool(TOOL.name, dict(args, version=data["version"],
                                         follow_up={"analysis_id": data["analysis_id"], "question": q["question"]}))
            assert follow.structuredContent["reply"] == q
    asyncio.run(run())

    release.catalog.retail["X"] = tuple(r for r in release.catalog.retail["X"] if r.week != "26W03")
    incomplete = explain_impact(release, ImpactRequest(**args))
    assert incomplete.products[0].channels["电商"].pressure == "unavailable"
    assert not incomplete.quote_changes and not incomplete.copy_changes
