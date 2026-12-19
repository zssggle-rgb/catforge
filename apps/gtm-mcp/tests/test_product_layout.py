import asyncio
from decimal import Decimal
from unittest.mock import patch

import pytest
from jsonschema import validate

from catforge_gtm.cli import CONSUMER_MAP, application
from catforge_gtm.consumer_map import NeedGroup, NeedLink, read_consumer_map
from catforge_gtm.market_size import read_market_study
from catforge_gtm.product_layout import LayoutCombination, ProductLayout, _overlaps, project_product_layout
from catforge_gtm.product_value import read_product_value_map
from test_product_value import bundle, sized, snap, valued
from test_transport import client


def _maps(snapshot):
    study = read_market_study(snapshot)
    product = read_product_value_map(snapshot)
    consumer = read_consumer_map(snapshot)
    needs = [NeedLink(sku=sku, node=consumer.members[sku].needs[0].node) for sku in ("A", "X")]
    group = NeedGroup(key="task:choice/1", basis="task", label="比较选择条件", skus=("A", "X"), links=needs,
                      audiences=(), scenes=(), concerns=(), product_values=(), channels=())
    return study, product, consumer.model_copy(update={"groups": (group,)})


def test_same_question_observed_gap_and_unknown_price(valued):
    rows = valued.catalog.retail["X"]
    valued.catalog.retail["X"] = tuple(r.model_copy(update={"amount": Decimal(500)})
                                      if (r.week, r.channel) == ("26W03", "电商") else r for r in rows)
    result = project_product_layout(valued, *_maps(valued), "电商")
    assert result.model_dump_json() == ProductLayout.model_validate_json(result.model_dump_json()).model_dump_json()
    assert set(result.members) == {"A", "B", "X", "Y", "Z"}
    first, second = result.coverage
    assert first.status == "covered" and first.own == ("A",) and first.market_reference == ("X",)
    assert first.observed_revenue == Decimal(800) and first.expected_cells == 2
    assert second.status == "observed_gap" and second.value == "VALUE2" and not second.own
    assert result.members["A"].pairs[0].need == "task:choice/1" and result.members["A"].pairs[0].question_nodes
    assert "B" not in result.unknown_band and "B" in result.unknown_need
    valued.catalog.retail.pop("B")
    result = project_product_layout(valued, *_maps(valued), "电商")
    assert result.coverage[1].status == "data_unknown" and result.coverage[1].unresolved == ("B",)


def test_only_same_question_links_form_layout_pairs(valued):
    study, product, consumer = _maps(valued)
    first = consumer.groups[0]
    bad = first.links[0].model_copy(update={"node": "different_question"})
    consumer = consumer.model_copy(update={"groups": (first.model_copy(update={"links": (bad, first.links[1])}),)})
    result = project_product_layout(valued, study, product, consumer, "电商")
    assert "A" in result.unlinked and not result.members["A"].pairs
    with pytest.raises(ValueError, match="版本不一致"):
        project_product_layout(valued, study, product, consumer.model_copy(update={"version": "other"}), "电商")


def test_overlap_uses_intersection_and_union_of_same_band_pairs(valued):
    result = project_product_layout(valued, *_maps(valued), "电商")
    a = result.members["A"]
    extra = LayoutCombination(value="extra", need="task:choice/1", question_nodes=("another",))
    b = result.members["B"].model_copy(update={"pairs": (*a.pairs, extra)})
    overlap, = _overlaps({"A": a, "B": b}, {("厨房", "高"): ["A", "B"]})
    assert overlap.basis == "partial_overlap" and overlap.union_count == 2
    assert overlap.combinations == (("VALUE1", "task:choice/1"),)


def test_mcp_reads_complete_layout_sections_and_keeps_demand_signature(valued):
    expected = project_product_layout(valued, *_maps(valued), "电商")

    async def run():
        async with client(application(valued, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == CONSUMER_MAP.name)
            args = {"category_code": "REFRIGERATOR", "view": "layout", "channel": "电商", "limit": 1}
            for section in ("coverage", "members", "overlaps"):
                all_rows = {} if section == "members" else []
                offset = 0
                while offset is not None:
                    query = args | {"section": section, "offset": offset, "version": expected.version}
                    result = await session.call_tool(tool.name, query)
                    assert not result.isError, result.content
                    validate(result.structuredContent, tool.outputSchema)
                    page = result.structuredContent["product_layout"]
                    assert page["authorized"] == len(expected.members)
                    if section == "members":
                        all_rows.update(page[section])
                    else:
                        all_rows.extend(page[section])
                    offset = page["next_offset"]
                assert all_rows == expected.model_dump(mode="json")[section]
            first = await session.call_tool(tool.name, {"category_code": "REFRIGERATOR"})
            alias = await session.call_tool(tool.name, {"category_code": "REFRIGERATOR", "view": "demand"})
            assert first.structuredContent == alias.structuredContent
            stale = await session.call_tool(tool.name, args | {"version": "different"})
            assert stale.isError

    with patch("catforge_gtm.consumer_map_report.read_product_layout", return_value=expected) as read:
        asyncio.run(run())
    read.assert_called_once()
