import pytest

from catforge_gtm.benchmark import read_product_benchmarks
from catforge_gtm.brand_capability import BrandCapability, project_brand_capability, read_brand_capability
from catforge_gtm.brand_value import read_brand_product_value
from catforge_gtm.catalog import Selector
from catforge_gtm.conditions import Dimension
from test_brand_value import bundle, same_brand, sized, snap, valued


def test_real_pipeline_keeps_unknown_tier_and_comparison_evidence(same_brand):
    result = read_brand_capability(same_brand, "测试品牌", channel="电商")
    assert result.model_dump_json() == BrandCapability.model_validate_json(result.model_dump_json()).model_dump_json()
    assert result.flagship_identification == "unavailable"
    assert result.authorized_skus == ("A", "B", "X")
    assert result.unknown_band_skus == ("B", "X")
    entry, = result.capabilities
    assert entry.leading_scope == "insufficient" and not entry.leading
    assert entry.insufficient == ("A",) and entry.not_comparable == ("B", "X")
    assert "旗舰归属待核" in result.text()


def test_leading_series_only_use_confirmed_series_with_same_conditions(same_brand):
    brand = read_brand_product_value(same_brand, "测试品牌")
    selectors = [Selector(value=sku, role=m.member.role) for sku, m in brand.members.items()]
    condition = Dimension(metric="body_width", maximum=600, unit="mm")
    profiles = read_product_benchmarks(same_brand, selectors, channel="电商", conditions=(condition,))
    item = profiles["B"].capabilities[0]
    for sku in ("A", "X"):
        profile = profiles[sku]
        row, = profile.capabilities
        profiles[sku] = profile.model_copy(update={"capabilities": (row.model_copy(update={"status": "leading"}),)})
    profiles["B"] = profiles["B"].model_copy(update={"capabilities": (item.model_copy(update={
        "target": item.target.model_copy(update={"status": "fail", "reason": "above_limit"})}),)})
    result = project_brand_capability(brand, profiles)
    capability, = result.capabilities
    assert capability.leading_scope == "multiple_series_examples"
    assert capability.leading == ("A", "X") and capability.declared_failure == ("B",)
    assert not capability.lagging
    assert {s.name for s in capability.series if s.leading} == {"甲系列", "乙系列"}
    x = profiles["X"]
    row, = x.capabilities
    profiles["X"] = x.model_copy(update={"capabilities": (row.model_copy(
        update={"target": row.target.model_copy(
            update={"condition": condition.model_copy(update={"maximum": condition.maximum + 1})})}),)})
    with pytest.raises(ValueError, match="比较条件不一致"):
        project_brand_capability(brand, profiles)
