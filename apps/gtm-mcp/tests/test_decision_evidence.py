"""Synthetic inputs use no category or model assumptions."""
import pytest

from catforge_gtm.category_projection import _materials
from catforge_gtm.decision_evidence import project_sources
from test_category_pack import _profile


@pytest.fixture
def case():
    p = _profile("X", "demo")
    edge = p["demand"]["X/R1"]["response"]["edges"]["S1"]
    edge["anchors"] = ["E1.1"]
    meta = dict(limits=[], source=p["source_sha256"])
    fields = {"width": {"status": "已确认", "label": "宽度", "boundary": "机身"}}

    def read():
        return project_sources("X", p, meta, {"VD": "安装"}, _materials(p, "fixture.dim"), fields)
    return p, meta, read


def test_legacy_scoped_and_missing(case):
    p, meta, read = case
    claim = next(c for c in read() if c.kind == "claim")
    assert claim.value == "柜门齐平" and claim.links[0].standard == "X/R1"
    reason = claim.links[0].reasons[0]
    meta["limits"] = ["removed_support"]
    assert not any(c.kind == "claim" for c in read())
    meta["decision_support"] = {reason: ["S1"]}
    assert claim in read()
    meta["decision_support"][reason] = ["S2"]
    assert claim not in read()
    meta["decision_support"][reason] = ["S1"]
    p["held_links"] = {"R1/S1": "review"}
    assert claim not in read()
    p["held_links"] = {}
    p["sources"]["E1"]["description"] = "另一原文"
    assert claim not in read()
    meta["source"] = "wrong"
    with pytest.raises(ValueError, match="混期"):
        read()


def test_located_conflict(case):
    p, meta, read = case
    p["parameters"]["P.width"] = dict(field="width", raw="无", evidence_id="dim")
    param = next(s for s in read() if s.kind == "parameter")
    assert param.value == "无" and param.boundary == "机身"
    p["conflicts"] = [dict(field="P.width", slot="E1", evidence_id="source-X")]
    assert not read()
    p["conflicts"] = [{}]
    assert not read()
    p["conflicts"] = []
    meta["limits"] = ["source_conflicts"]
    assert not read()


def test_audience_conflict_keeps_independent_parameters(case):
    p, _, read = case
    p["parameters"]["P.mode"] = dict(field="mode", raw="auto", evidence_id="mode-X")
    p["conflicts"] = [dict(field="P.mode", slot="E2", evidence_id="people-X")]
    rows = read()
    assert {s.evidence_id for s in rows if s.kind == "parameter"} == {"width-X"}
    assert all("people-X" not in s.evidence_id for s in rows)
    p["conflicts"][0]["field"] = "P.width"
    assert not any(s.kind == "parameter" for s in read())
    p["conflicts"][0]["evidence_id"] = "other"
    assert not read()
    p["conflicts"][0]["evidence_id"] = "people-X"
    p["sources"]["E2"] = p["sources"]["E1"]
    assert not read()


def test_local_rule_identity_and_source(case):
    p, meta, read = case
    rule = dict(source=meta["source"], version=1, sku="X", closed=False, slots=[], fields=[],
                holds=[], priority=["H1"], compare_only=[], disputed=[], background=[],
                paths={"R1": {"S1": {"E1.1": ["H1"]}}})
    meta.update(evidence_scope=rule, limits=["unresolved"], decision_support={"H1": ["S1"]})
    assert {c.kind for c in read()} == {"claim", "parameter"}
    rule["paths"]["R1"]["S1"] = {"E1.2": ["H1"]}
    assert {c.kind for c in read()} == {"parameter"}
    rule["fields"] = ["P.width"]
    assert not read()
    rule["sku"] = "other"
    with pytest.raises(ValueError, match="范围"):
        read()
    rule["source"] = "wrong"
    with pytest.raises(ValueError, match="混版"):
        read()
