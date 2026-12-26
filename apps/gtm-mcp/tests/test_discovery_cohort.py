"""The extra scan must fail closed without changing the authorised participants."""
from types import SimpleNamespace

import pytest

from catforge_gtm.discovery_cohort import discovery_cohorts
from catforge_gtm.cli import _worker_meta
from test_business_priority import pack_snapshot
from test_diagnosis_findings import report, two
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized


def test_reconcile_and_keep_local_limit(two):
    snapshot = pack_snapshot(two)
    pack = snapshot.category_pack
    pack.cards["A"]["market"] = "example"
    inputs = report(snapshot).decision_inputs
    before = inputs.model_dump()
    use = SimpleNamespace(evidence=["first", "second"])
    reason = SimpleNamespace(role="重要", benefit="example", uses=[use])
    pack.purchase_contexts["A"] = SimpleNamespace(reasons={"h": reason})
    cohorts = discovery_cohorts(snapshot, "A", inputs)
    assert len(cohorts) == 2
    for row, original in zip(cohorts, inputs.panels, strict=True):
        assert row.cohort == original.cohort and len(row.members) == original.comparable
        assert row.members["A"].series == original.series["A"]
        assert row.members["A"].leads["t"].benefits[0].evidence == ("first", "second")
        assert not row.members["X"].leads
    assert inputs.model_dump() == before
    reason.role = "待核"
    assert not discovery_cohorts(snapshot, "A", inputs)[0].members["A"].leads["t"].benefits
    pack.cards["A"]["limits"] = ["source_conflicts"]
    assert not discovery_cohorts(snapshot, "A", inputs)[0].members["A"].leads


def test_worker_supplement_is_bound_to_the_same_diagnosis(two):
    snapshot = pack_snapshot(two)
    snapshot.category_pack.cards["A"]["market"] = "example"
    data = report(snapshot)
    snapshots = {data.scope.category_code: snapshot}
    rows = _worker_meta(snapshots, data)["catforge/cohorts"]
    assert [r["cohort"] for r in rows] == [p.cohort for p in data.decision_inputs.panels]
    assert _worker_meta({}, data) is None
    assert _worker_meta(snapshots, object()) is None
    assert _worker_meta(snapshots, data.model_copy(update={"version": "other"})) is None
    changed = data.decision_inputs.model_copy(update={"edition": "0"*64})
    assert _worker_meta(snapshots, data.model_copy(update={"decision_inputs": changed})) is None


def test_reject_foreign_or_mixed_panels(two):
    snapshot = pack_snapshot(two)
    snapshot.category_pack.cards["A"]["market"] = "example"
    inputs = report(snapshot).decision_inputs
    with pytest.raises(ValueError, match="范围"):
        discovery_cohorts(snapshot, "X", inputs)
    with pytest.raises(ValueError, match="范围"):
        discovery_cohorts(snapshot, "A", inputs.model_copy(update={"edition": "0"*64}))
    altered = inputs.panels[0].model_copy(update={"cohort": "0"*64})
    with pytest.raises(ValueError, match="周表"):
        discovery_cohorts(snapshot, "A", inputs.model_copy(update={"panels": (altered,)}))
