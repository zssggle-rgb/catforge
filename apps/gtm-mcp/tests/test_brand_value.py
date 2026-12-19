import asyncio

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Material
from catforge_gtm.categories import RoutingError
from catforge_gtm.cli import VALUE_MAP, application
from catforge_gtm.brand_value import BrandProductValue, project_brand_product_value, read_brand_product_value
from catforge_gtm.product_value import read_product_value_map
from test_product_value import bundle, sized, snap, valued
from test_transport import client


@pytest.fixture
def same_brand(valued):
    for sku in ("A", "X", "B"):
        p = valued.catalog.products[sku]
        valued.catalog.products[sku] = p.model_copy(update={"brand": "测试品牌", "sub_brand": "非系列名"})
    valued.knowledge.parameters["product_series"] = {"label": "产品系列", "status": "已确认"}
    for sku, series in (("A", "甲系列"), ("X", "乙系列"), ("B", "-")):
        valued.catalog.materials[sku] += (
            Material(evidence_id=sku + "-series", kind="parameter", source="fixture",
                     label="product_series", value=series),)
    return valued


def test_brand_projection_preserves_value_evidence_and_series_gaps(same_brand):
    data = read_product_value_map(same_brand)
    result = project_brand_product_value(same_brand, data, "测试品牌")
    assert result.model_dump_json() == BrandProductValue.model_validate_json(result.model_dump_json()).model_dump_json()
    assert set(result.members) == {"A", "B", "X"} and result.members["X"].member.role == "competitor"
    assert result.unknown_series_skus == ("B",)
    first, second = result.values
    assert first.basis == "multiple_series" and second.basis == "one_series"
    assert {s.name for s in first.series} == {"甲系列", "乙系列"}
    assert first.unknown_series_skus == ("B",) and first.missing_solution_skus == ("B",)
    assert result.members["A"].member.values["VALUE1"][0].solutions[0].point_node
    with pytest.raises(RoutingError):
        project_brand_product_value(same_brand, data.model_copy(update={"version": "older"}), "测试品牌")
    with pytest.raises(RoutingError):
        read_brand_product_value(same_brand, "非系列名")
    same_brand.knowledge.parameters["product_series"]["status"] = "待核"
    limited = project_brand_product_value(same_brand, data, "测试品牌")
    assert limited.values[0].basis == "series_unresolved" and len(limited.unknown_series_skus) == 3


def test_mcp_brand_uses_existing_map_tool(same_brand):
    async def run():
        async with client(application(same_brand, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == VALUE_MAP.name)
            args = {"category_code": "REFRIGERATOR", "brand": "测试品牌", "limit": 1}
            first = await session.call_tool(tool.name, args)
            assert not first.isError, first.content
            report = first.structuredContent
            validate(report, tool.outputSchema)
            assert report["question_id"] == "PR-01" and report["authorized_members"] == 3
            members = await session.call_tool(tool.name, args | {"value_code": "VALUE1", "view": "members",
                                                                 "version": report["version"], "offset": 2})
            assert members.structuredContent["members"][0]["member"]["market"]["sku"] == "X"
            original = await session.call_tool(tool.name, {"category_code": "REFRIGERATOR"})
            empty_brand = await session.call_tool(tool.name, {"category_code": "REFRIGERATOR", "brand": None})
            assert original.structuredContent["question_id"] == "PR-03"
            assert original.structuredContent == empty_brand.structuredContent
    asyncio.run(run())
