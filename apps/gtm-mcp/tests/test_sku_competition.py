import pytest

from catforge_gtm.category_pack import configured
from catforge_gtm.sku_competition import select, study
from test_categories import samples
from test_category_pack import CODE, _pack
from test_product_diagnosis import with_history


@pytest.fixture
def bound(tmp_path, monkeypatch):
    group = samples()
    group[CODE] = with_history(group[CODE])
    _pack(tmp_path, group[CODE], monkeypatch, anchored=True, scoped=True)
    return configured(group)[CODE]


def test_ledger_and_asymmetric_eligibility(bound):
    x = study(bound, "A", ["X"], "电商")
    assert x == study(bound, "A", ["X"], "电商")
    assert select(bound, "A", (), 5) == ("X",)
    role, = x.competitor_roles
    assert role.forward[0].state == "具备"
    assert not role.reverse
    assert role.primary == "价格压力对手"
    own, peer = x.price_volume_analysis.trades
    assert own.current == 32 and peer.current == 38
    assert str(peer.price) == "103.68"
    assert str(peer.gap) == "6.32"
    assert peer.pressure == "watch"
    assert x.price_volume_analysis.scenarios[0].minimum_units == 34
    assert x.price_volume_analysis.samples[0].count == 3
    assert x.selling_point_analysis.common == ("与橱柜齐平",)
    assert all(p.sku in {"A", "X"} for p in x.evidence_index.values())


@pytest.mark.parametrize("peers", [("A",), ("B",), ("X", "X"), ("peer-0",), ("wrong",)])
def test_no_grant_expansion(bound, peers):
    with pytest.raises(ValueError):
        study(bound, "A", peers, "电商")


def test_missing_is_neither_zero_nor_negative_signal(bound):
    bound.catalog.retail["X"] = bound.catalog.retail["X"][:-1]
    x = study(bound, "A", (), "电商")
    t = x.price_volume_analysis.trades[1]
    assert t.missing == ("26W08",)
    assert t.pressure == "unavailable"
    assert t.current is None and t.gap is None and t.peak_excluded is None
    assert x.price_volume_analysis.peer_units is None
    assert x.selling_point_analysis.values[0].covered_pct is None
    assert x.price_volume_analysis.samples[0].count == 2
