"""A reason may be visible only through an approved path of this subject."""
import pytest

from catforge_gtm.decision_evidence import claim_sources
from catforge_gtm.purchase_context import purchase_context
from test_category_pack import _profile


@pytest.fixture
def state():
    b = _profile("A", "device")
    b["demand"]["A/R1"]["response"]["edges"]["S1"]["anchors"] = ["E1.1"]
    b["sources"]["E3"] = dict(kind="positioning", title="移动办公", evidence_id="pos")
    b["passages"]["E3.2"] = dict(slot="E3", evidence_id="pos", text="移动办公")
    b["position"] = dict(text="随身设备", refs=["E3.2"])
    meta = dict(limits=[], source=b["source_sha256"])
    return b, meta, claim_sources("A", b, meta, {})


def test_context_for_pinned_claims(state):
    b, meta, rows = state
    v = purchase_context("A", *state)
    assert v.audience == {"people-A": "装修家庭"} and v.position_refs == ("pos/E3.2",)
    assert v.headings == {"source-A": "平嵌"}
    use = v.reasons["H1"].uses[0]
    assert (use.evidence, use.scene, use.task) == (("source-A/E1.1",), "装修", "安装")
    b["sources"]["E3"]["title"] = "其他"
    b["reasons"]["H1"]["role"] = "临时"
    v = purchase_context("A", *state)
    assert v.position is None and v.reasons["H1"].role == "待核"
    b["reasons"]["H1"]["standards"] = []
    with pytest.raises(ValueError, match="原句"):
        purchase_context("A", *state)


def test_held_edges_and_identity(state):
    b, meta, rows = state
    for key in ("R1", "S1", "H1"):
        assert purchase_context("A", b, dict(meta, decision_holds=[key]), rows) is None
    assert purchase_context("A", b, dict(meta, limits=["source_conflicts"]), rows) is None
    assert purchase_context("A", b, dict(meta, decision_holds=["position"]), rows).position is None
    with pytest.raises(ValueError, match="版本"):
        purchase_context("B", *state)
    link = rows[0].links[0].model_copy(update=dict(standard="B/R1"))
    with pytest.raises(ValueError, match="跨款"):
        purchase_context("A", b, meta, (rows[0].model_copy(update=dict(links=(link,))),))
    b["conflicts"] = [dict(evidence_id="source-A/E1.1")]
    assert purchase_context("A", *state) is None
