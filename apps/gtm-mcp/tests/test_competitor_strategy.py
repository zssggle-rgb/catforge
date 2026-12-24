import asyncio

from jsonschema import validate

from catforge_gtm.cli import MARKET_SIZE, application
from catforge_gtm.catalog import Material, Weekly
from catforge_gtm.semantic import Membership
from test_market_size import bundle, sized, snap
from test_product_value import valued
from test_transport import client


def test_strategy_keeps_registration_and_observed_mix_separate(valued):
    x = valued.catalog.products["X"]
    valued.catalog.products["Y"] = valued.catalog.products["Y"].model_copy(update={"brand": x.brand})
    valued.knowledge.profiles["Y"].memberships.append(
        Membership(sku="Y", market="阳台", node="market:balcony", basis="verified"))
    valued.catalog.materials["X"] += (Material(evidence_id="launch-X", source="test", kind="parameter",
                                               label="online_week", value="2026年2周"),)
    for sku, amounts in (("X", [10, 20, 30]), ("Y", [30, 20, 10])):
        valued.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=f"26W{i:02d}", channel="电商", quantity=1, amount=amount,
                   source="test", evidence_id=f"{sku}/{i}") for i, amount in enumerate(amounts, 1))

    async def run():
        async with client(application(valued, "fixture")) as session:
            args = dict(category_code="REFRIGERATOR", brand=x.brand, channel="电商", view="competitor_strategy")
            reply = await session.call_tool(MARKET_SIZE.name, args)
            assert not reply.isError, reply.content
            data = reply.structuredContent
            validate(data, MARKET_SIZE.outputSchema)
            assert data["question_id"] == "CR-02" and data["strategy_shift"] == "unverified"
            assert data["configuration_history"] == "unavailable"
            assert data["periods"] == [["26W01"], ["26W02"], ["26W03"]]
            action, = data["observed_actions"]
            assert action["registration_in_window"]["evidence"][0]["evidence_id"] == "launch-X"
            assert not action["quote_changes"] and not action["wording_changes"]
            channel, = data["channels"]
            assert channel["cohort_skus"] == ["X", "Y"]
            assert {r["market"]: r["revenue_mix_shift"] for r in channel["groups"]} == {"厨房":"toward", "阳台":"away"}
            assert (await session.call_tool(MARKET_SIZE.name, dict(args, brand=None))).isError
            q = data["follow_ups"][0]
            again = await session.call_tool(MARKET_SIZE.name, dict(args, version=data["version"],
                                           follow_up={"analysis_id":data["analysis_id"],"question":q["question"]}))
            assert again.structuredContent["reply"] == q
    asyncio.run(run())
