from types import SimpleNamespace as Obj
import pytest

from catforge_gtm.catalog import canonical_hash
from catforge_gtm.category_reports import _limits
from catforge_gtm.choices import ChoiceScope
from catforge_gtm.analysis import Report
from catforge_gtm.purchase_outcomes import bind_outcomes, contrasts, pair_materials, requested


def fixture():
    row = dict(axis=None, reasons=["h", "j"], questions=["能减少噪声吗"], left=["a/e"], right=["b/f"], match="P")
    value = {"a": {"b": [row]}}
    assets = {"outcomes": {"files": {"projection": canonical_hash(value)}}}
    root = dict(assets=assets, outcomes=value, scope={}, edition=canonical_hash([{}, assets]))
    cards = {"a": {"tracking": ["b"]}, "b": {}}
    claims = {s: [Obj(evidence_id=v, kind="claim", links=[Obj(reasons=[r])], value=text)]
              for s, v, r, text in (("a", "a/e", "h", "低噪声"), ("b", "b/f", "j", "夜间减少噪声"))}
    return root, cards, claims


def test_comparison_keeps_scope_direction_and_veto():
    root, cards, evidence = fixture()
    pack = Obj(outcomes=bind_outcomes(root, cards, evidence), decision_sources=evidence,
               cards=cards, differences={}, routes={})
    pair, = pair_materials(pack, "a", "b")
    assert (pair.left, pair.right, pair.basis, pair.reason) == ("低噪声", "夜间减少噪声", "P", "h")
    assert not list(pair_materials(pack, "b", "a"))
    cards["b"]["evidence_scope"] = {"closed": True}
    assert not list(pair_materials(pack, "a", "b"))
    del cards["b"]["evidence_scope"]
    pack.outcomes["a", "b"] = [pack.outcomes["a", "b"][0].model_copy(update={"match": "U"})]
    assert not list(pair_materials(pack, "a", "b"))


def test_reverse_reference_is_not_a_primary_claim():
    ref = dict(status="同标准资料待核", left=dict(evidence_id="x", ref="1", text="甲"),
               right=dict(evidence_id="y", ref="2", text="乙"))
    item = dict(reference=ref, evidence=None)
    pack = Obj(cards={"a": {"reasons": {"q": dict(text="耐用")}}, "b": {}},
               differences={("a", "b"): {"q": item}}, routes={})
    pair, = pair_materials(pack, "b", "a")
    assert (pair.left, pair.right, pair.left_ids, pair.basis, pair.reason) == ("乙", "甲", ("y/2",), "R", None)
    ref["status"] = "暂不作同题比较"
    assert not list(pair_materials(pack, "a", "b"))


def test_partial_limits_are_local():
    text = _limits({"limits": ["unresolved", "withheld", "future", "other"]})
    assert "证据归属" in text and "暂缓使用" in text and text.count("适用范围") == 1


def test_choice_release_can_project_a_tracking_board():
    scope = ChoiceScope(instance="site", project_id="test", source_id="default", category_code="C",
                        snapshot="snapshot", fact_manifest_hash="a" * 64, period="period")
    result = Report(source="published", version="v", scope=scope, top_n=3, status="ok", summary="checked")
    assert result.scope == scope and "algorithm" not in result.scope.model_dump()


def test_no_cross_grant_or_reverse():
    root, cards, evidence = fixture()
    assert not bind_outcomes({"assets": {}}, cards, evidence)
    assert not bind_outcomes(root, {"a": cards["a"]}, evidence)
    pack = Obj(outcomes=bind_outcomes(root, cards, evidence), decision_sources=evidence)
    assert not list(contrasts(pack, "b", "a"))
    assert "部分重合" in requested(pack, "a", "b", "噪声如何")[1]
    assert requested(pack, "a", "b", "共同卖点如何") is None
    assert "夜间减少噪声" in list(contrasts(pack, "a", "b"))[0][1][1]


def test_stale_claim_or_edition():
    root, cards, evidence = fixture()
    evidence["a"][0].links.clear()
    with pytest.raises(ValueError):
        bind_outcomes(root, cards, evidence)
    root["outcomes"]["a"]["b"][0]["match"] = "D"
    with pytest.raises(ValueError):
        bind_outcomes(root, cards, evidence)
