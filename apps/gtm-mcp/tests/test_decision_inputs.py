"""Decision evidence is scoped to the approved model and fixed market."""

from catforge_gtm.catalog import Material
from catforge_gtm.decision_inputs import Sales, reported_sales
from test_business_priority import pack_snapshot
from test_diagnosis_findings import channel, report, two
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized


def test_same_scope_and_missing_observations(two):
    assert report(two).decision_inputs is None
    snapshot = pack_snapshot(two)
    snapshot.category_pack.cards["A"]["market"] = "example"
    snapshot.catalog.materials["A"] = (
        Material(kind="parameter", evidence_id="e", source="table", label="field", value="无"),
        Material(kind="parameter", evidence_id="x", source="table", label="field", value="-"),
    )
    snapshot.knowledge.parameters["field"] = {"status": "已确认", "label": "功能"}
    result = report(snapshot)
    inputs = result.decision_inputs
    assert {p.sku: p.role for p in inputs.products} == {"A": "subject", "B": "sibling", "X": "peer"}
    assert all(not any(panel.series["B"]) for panel in inputs.panels)
    assert next(p for p in inputs.products if p.role == "subject").sources[0].value == "无"
    assert inputs.panels[0].cohort == result.channels[0].market.cohort_sha256
    assert len(inputs.panels[0].totals) == len(inputs.weeks) == 8
    assert len(inputs.panels[0].reported) == len(inputs.weeks)
    snapshot.catalog.retail["X"] = snapshot.catalog.retail["X"][1:]
    incomplete = report(snapshot).decision_inputs
    assert any(None in p.series["X"] and "X" not in p.included for p in incomplete.panels)
    snapshot.category_pack.cards["A"]["limits"] = ["source_conflicts"]
    assert not next(p for p in report(snapshot).decision_inputs.products if p.sku == "A").sources


def test_reported_market_excludes_outsiders_and_preserves_empty_weeks():
    zero = Sales(units=0, revenue=0)
    sold = Sales(units=3, revenue=4)
    cells = {("A", 1): zero, ("A", 2): sold, ("B", 2): sold, ("C", 1): sold}
    first, second, last = reported_sales(cells, {"A", "B"}, [1, 2, 3])
    assert first.units == 0 and first.observed_skus == 1
    assert (second.units, second.revenue, second.observed_skus) == (6, 8, 2)
    assert last is None
