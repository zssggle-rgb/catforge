"""Regression at the graph boundary, including deliberately corrupted receipts."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from catforge_gtm.business_priority import core_proofs, _proof_use
from catforge_gtm.category_pack import configured
from catforge_gtm.category_projection import _direct_evidence
from catforge_gtm.expert_dispatch import CategoryProfile, dispatch
from catforge_gtm.message_strategy import MessageFocus
from test_category_pack import CODE, _pack, _profile, samples


@pytest.fixture
def graph(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "tools/category_pipeline"))
    import check_sku_evidence as checks

    sources = samples()
    before = sources[CODE]
    before.knowledge.parameters["width"] = dict(label="宽度", status="已确认", unit="mm")
    _pack(tmp_path, before, monkeypatch, anchored=True)
    snaps = configured(sources)
    snap = snaps[CODE]
    assert snap.knowledge.parameters == before.knowledge.parameters
    before.knowledge.parameters["width"]["unit"] = "changed"
    assert snap.knowledge.parameters["width"]["unit"] == "mm"
    assert snap.knowledge.profiles is not before.knowledge.profiles

    def load(name):
        return json.loads((tmp_path / (name + ".json")).read_text())

    def strategy(sku):
        result = dispatch(snaps, CategoryProfile(sku=sku, profile_type="message_strategy",
                                                 category_code=CODE, message_focus=MessageFocus()))
        return result.strategy.model_dump(mode="json")

    root = load("snapshot")
    fields = dict(root["scope"], fields=deepcopy(snap.knowledge.parameters))
    return checks, snap, fields, load("basis"), load("needs"), root, strategy


def test_independent_audit_and_scope(graph):
    checks, snap, fields, basis, needs, root, strategy = graph
    data = {s: strategy(s) for s in ("A", "B")}
    result = checks.audit(snap, fields, basis, needs, root, list(data), data)
    assert [row["usage"] for row in result] == [{"draft": 1}, {"internal": 1}]
    for sku, use in (("A", "draft"), ("B", "internal")):
        proofs = core_proofs(snap.category_pack, sku)
        assert _proof_use(snap, sku, proofs[0], proofs) == use
        assert _proof_use(snap, sku, proofs[0].model_copy(update={"ref": "E1.2"}), proofs) == "analysis"
        p = proofs[0].model_dump()
        plan = dict(watch=dict(version=snap.version, sku=sku), proof=p, proof_use=use, basis=p["quote"],
                    action="copy_test" if use == "draft" else "hold", verify="未核验前不投放")
        checks.check_plan(data[sku], plan)
        with pytest.raises(ValueError):
            checks.check_plan(data[sku], dict(plan, proof=dict(p, quote="wrong")))
        if use == "internal":
            with pytest.raises(ValueError):
                checks.check_plan(data[sku], dict(plan, action="copy_test"))
    snap.knowledge.parameters.clear()
    with pytest.raises(ValueError, match="字段字典"):
        checks.audit(snap, fields, basis, needs, root, list(data), data)
    assert strategy("A")["messages"][0]["routes"][0]["use"] == "analysis"


@pytest.mark.parametrize("case", ["held", "omitted", "wrong_ref", "wrong_sku", "audience", "copy", "unit",
                                  "invented", "withdrawn", "other_group", "no_scene", "quote"])
def test_detects_unsafe_or_missing_routes(graph, case):
    checks, snap, fields, basis, needs, root, strategy = graph
    data = strategy("B")
    msg = data["messages"][0]
    route = msg["routes"][0]
    raw = basis["profiles"]["B"]
    if case == "held":
        raw["held_links"] = {"R1/S1": []}
    elif case == "omitted":
        msg["routes"].clear()
    elif case == "wrong_ref":
        route["anchors"][0]["ref"] = "E1.2"
    elif case == "wrong_sku":
        route["need_node"] = "A/R1"
    elif case == "audience":
        route["audiences"] = strategy("A")["messages"][0]["routes"][0]["audiences"]
    elif case == "copy":
        data["reviews"][0]["suggestion"] = "unapproved"
    elif case == "unit":
        msg["point"]["specifications"][0]["definition"]["unit"] = "wrong"
    elif case == "invented":
        route["use"] = "draft"
    elif case == "withdrawn":
        root["products"]["B"]["limits"] = ["removed_support"]
    elif case == "other_group":
        route["benefits"][0]["code"] = "unrelated"
    elif case == "no_scene":
        route["scenes"].clear()
    elif case == "quote":
        msg["point"]["quotes"][0]["excerpt"] += "extra"
    with pytest.raises(ValueError):
        checks.audit(snap, fields, basis, needs, root, ["B"], {"B": data})


def test_held_question_cannot_authorize_another_question():
    b = _profile("X", "display")
    b["demand"]["X/R2"] = deepcopy(b["demand"]["X/R1"])
    b["reasons"]["H1"]["standards"].append("X/R2")
    for entry in b["demand"].values():
        entry["response"]["edges"]["S1"]["anchors"] = ["E1.1"]
    b["held_links"] = {"R1/S1": []}
    result = _direct_evidence(b, "X", b["points"])
    assert set(result) == {"X/R2"} and result["X/R2"]["S1"][0]["reasons"] == ["H1"]
    b["sources"]["E1"]["evidence_id"] = "wrong"
    assert not _direct_evidence(b, "X", b["points"])["X/R2"]["S1"]


def test_paragraph_does_not_extend_permission(graph):
    _, snap, _, _, _, _, _ = graph
    pack = snap.category_pack
    route = pack.routes["A"][0]
    route["text"] += "，另有未经审核的内容"
    ref = dict(left=route, status="部分利益相通", review={"verified": True})
    pack.differences["A", "X"]["H1"]["reference"] = ref
    proof, = core_proofs(pack, "A", "X")
    assert proof.comparison == "partial" and proof.ref == route["ref"]
    assert proof.quote in route["text"] and proof.quote != route["text"]
    assert _proof_use(snap, "A", proof, [proof]) == "draft"
    assert _proof_use(snap, "A", proof.model_copy(update={"point": "S2"}), [proof]) == "analysis"
    ref["left"] = dict(route, ref="unrelated")
    assert core_proofs(pack, "A", "X")[0].comparison is None


def test_out_of_scope_phrase_keeps_only_verifiable_fragment(graph):
    from catforge_gtm.definition import SellingPoint, Quote
    from catforge_gtm.message_strategy import MessageRoute, _scope

    item = graph[-1]("A")["messages"][0]
    point = SellingPoint.model_validate(item["point"])
    route = MessageRoute.model_validate(item["routes"][0])
    assert _scope(route, point).use == "draft"
    foreign = Quote(evidence_id="unrelated", excerpt="操作无需重复确认")
    mixed = point.model_copy(update={"quotes": (*point.quotes, foreign)})
    assert _scope(route, mixed).use == "internal"
    for status in ("资料不足", "已撤回，不支持", "单位待核"):
        assert _scope(route.model_copy(update={"upstream_support": status}), mixed).use == "analysis"
    assert _scope(route.model_copy(update={"scenes": ()}), point).use == "analysis"
    assert _scope(route.model_copy(update={"anchors": ()}), point).use == "analysis"


def test_unknown_and_conflicting_configuration_keeps_underlying_claim(graph):
    from catforge_gtm.definition import _specification
    from catforge_gtm.catalog import Material
    from catforge_gtm.knowledge import ParameterInfo

    m = Material(kind="parameter", evidence_id="spec", label="finish", value="浅灰", source="fixture")
    assert _specification(m, ParameterInfo(), "机身").caution
    color = ParameterInfo(label="颜色", status="已确认")
    assert _specification(m, color, "外观", ("纯白面板",)).caution
    assert not _specification(m, color, "外观", ("浅灰面板",)).caution
    assert _specification(m.model_copy(update={"value": "-"}), color, "外观").caution
