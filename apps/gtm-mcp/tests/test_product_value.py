import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.battlefield_strength import read_battlefield_strength
from catforge_gtm.catalog import Material, Weekly
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.product_value import ProductValueMap, read_product_value_map
from catforge_gtm.semantic import Definition, Relation
from test_market_size import bundle, sized, snap
from test_transport import client


@pytest.fixture
def valued(sized):
    def attach(sku, code, quote="节能"):
        p = sized.knowledge.profiles[sku]
        p.covered.add("claim")
        node = "claim:" + code
        p.definitions[node] = Definition(domain="claim", node=node, kind="common_selling_point",
                                         code=code, title=code, attributes={})
        source = (next(r.target for r in p.relations if r.name == "提炼自") if sku != "B" else "b:4")
        p.relations.extend((
            Relation(domain="claim", source=sized.catalog.products[sku].node, target=node, name="具有通用卖点",
                     evidence={"source_ids": [source]}),
            Relation(domain="claim", source=source, target=node, name="表达", evidence={"quote": quote}),
        ))
        p.relations.append(p.relations[-1])  # identical evidence must count only once
    sized.catalog.materials["B"] = (Material(evidence_id="b:4", kind="selling_point", source="test", value="节能"),)
    sized.knowledge.versions["claim"] = sized.knowledge.versions["parsed"]
    attach("A", "VALUE1")
    attach("X", "VALUE1")
    attach("B", "VALUE1")
    attach("X", "VALUE2")
    sized.knowledge.profiles["Y"].covered.add("claim")
    return sized


def test_full_map_keeps_authorization_overlap_and_observed_ranges(valued):
    data = read_product_value_map(valued)
    assert data.model_dump_json() == ProductValueMap.model_validate_json(data.model_dump_json()).model_dump_json()
    assert {m.market.sku for m in data.members} == {"A", "B", "X", "Y", "Z"}
    assert (data.mapped, data.multiple_values, data.claim_review_missing, data.no_confirmed_value) == (3, 1, 1, 1)
    one, two = data.values
    assert one.skus == ("A", "B", "X") and two.skus == ("X",)
    relation, = data.intersections
    assert (relation.intersection, relation.union) == (1, 3)
    assert one.solution_unknown == ("B",)
    assert one.solutions[0].skus == ("A", "X")
    assert one.retail[-1].channel.current.revenue == Decimal("399.999")
    assert one.solutions[0].retail[-1].channel.current.revenue == 300
    assert two.retail[-1].channel.current.revenue is None
    assert sum(b.revenue for b in one.retail[-1].bands if b.revenue is not None) == Decimal("399.999")
    a = data.members[0]
    proof, = a.values["VALUE1"]
    assert proof.quote == "节能" and proof.solutions[0].question_nodes
    assert proof.source.evidence_id and proof.solutions[0].point_node


def test_reject_disagreeing_membership(valued):
    p = valued.knowledge.profiles["B"]
    e = p.relations[0]
    assert e.name == "具有通用卖点"
    p.relations[0] = e.model_copy(update={"evidence": {"source_ids": ["different"]}})
    with pytest.raises(ValueError, match="原文范围不同"):
        read_product_value_map(valued)


def test_mcp_directory_member_pages_and_missing_prerequisite(valued, sized):
    async def run():
        async with client(cli.application(valued, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.VALUE_MAP.name)
            args = {"category_code": "REFRIGERATOR", "limit": 1}
            validate(args, tool.inputSchema)
            first = await session.call_tool(tool.name, args)
            assert not first.isError, first.content
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["matches"] == 2 and data["next_offset"] == 1
            version = data["version"]
            members = await session.call_tool(tool.name, args | {"view": "members", "value_code": "VALUE1",
                                                                 "version": version, "offset": 2})
            assert members.structuredContent["members"][0]["market"]["sku"] == "X"
            assert list(members.structuredContent["members"][0]["values"]) == ["VALUE1"]
            solutions = await session.call_tool(tool.name, args | {"value_code": "VALUE1", "version": version})
            assert solutions.structuredContent["solutions"][0]["skus"] == ["A", "X"]
            for bad in ({"offset": 1}, {"value_code": "unknown"}, {"version": "stale"}, {"category_code": "TV"}):
                assert (await session.call_tool(tool.name, args | bad)).isError
        sized.knowledge.versions.pop("claim")
        async with client(cli.application(sized, "fixture")) as session:
            assert cli.VALUE_MAP.name not in {t.name for t in (await session.list_tools()).tools}

    asyncio.run(run())


def test_battlefield_strength_keeps_unknown_price_and_one_side_observations(valued):
    valued.catalog.retail["X"] = (
        Weekly(sku="X", week="26W03", channel="电商", quantity=1, amount=150, source="test", evidence_id="X-pay"),
    )

    async def run():
        async with client(cli.application(valued, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.VALUE_MAP.name)
            args = dict(category_code="REFRIGERATOR", view="battlefield_strength", market="厨房",
                        channel="电商", limit=1)
            validate(args, tool.inputSchema)
            first = await session.call_tool(tool.name, args)
            assert not first.isError, first.content
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["total_battlefields"] == 2 and data["next_offset"] == 1
            assert data["field_intersections"][0]["members"] == 1
            field, = data["battlefields"]
            assert field["member_skus"] == ["X"]
            row, = field["channels"]
            high = next(c for c in row["price_cells"] if c["band"] == "高")
            assert high["competitor_skus"] == ["X"] and high["position"] == "own_not_observed"
            assert high["own_revenue"] is None and high["competitor_revenue"] == "150"
            assert {v["code"] for v in high["values"]} == {"VALUE1", "VALUE2"}
            second = await session.call_tool(tool.name, dict(args, offset=1, version=data["version"]))
            assert not second.isError and second.structuredContent["next_offset"] is None
            invalid = await session.call_tool(tool.name, dict(args, field="不存在"))
            assert invalid.isError and not invalid.structuredContent
    asyncio.run(run())


def test_battlefield_strength_rejects_mixed_windows_versions_and_roles(valued):
    study = read_market_study(valued)
    values = read_product_value_map(valued)
    earlier = read_product_value_map(valued, SizingFilter(week="26W02"))
    roles = valued.catalog.grant.own
    for wrong in (earlier, values.model_copy(update={"version": "old"}),
                  values.model_copy(update={"weekly_edition": values.weekly_edition.model_copy(
                      update={"version": "stale"})})):
        with pytest.raises(ValueError, match="不一致"):
            read_battlefield_strength(study, wrong, roles)
    with pytest.raises(ValueError, match="授权成员"):
        read_battlefield_strength(study, values.model_copy(update={"members": values.members[:-1]}), roles)
    with pytest.raises(ValueError, match="角色"):
        read_battlefield_strength(study, values, frozenset())


def test_competitor_profile_uses_exact_brand_and_retains_value_proof(valued):
    async def run():
        async with client(cli.application(valued, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)
            args = dict(category_code="REFRIGERATOR", view="competitor_profile",
                        brand=valued.catalog.products["X"].brand, channel="另渠道")
            validate(args, tool.inputSchema)
            reply = await session.call_tool(tool.name, args)
            assert not reply.isError, reply.content
            data = reply.structuredContent
            validate(data, tool.outputSchema)
            assert data["question_id"] == "CR-01" and data["series_status"] == "available"
            assert data["series_groups"][0]["member_evidence"]["X"][0]["evidence_id"] == "series-X"
            assert not data["series_unknown_skus"]
            member, = data["members"]
            assert member["market"]["sku"] == "X" and member["role"] == "competitor"
            assert member["values"]["VALUE1"][0]["source"]["evidence_id"]
            assert [row["skus"] for row in data["value_groups"]] == [["X"], ["X"]]
            assert data["layouts"][0]["totals"]["current"]["revenue"] == "140"
            for change in (dict(brand=None), dict(brand="不存在"), dict(brand=valued.catalog.products["A"].brand),
                           dict(category_code="TV"), dict(version="stale")):
                assert (await session.call_tool(tool.name, dict(args, **change))).isError
    valued.catalog.materials["X"] += (Material(kind="parameter", label="product_series", value="系列示例",
                                               evidence_id="series-X", source="test"),)
    asyncio.run(run())
