"""Cross-category evidence, including deliberately different technical approaches."""
from types import SimpleNamespace

import pytest
from catforge_gtm.category_grounding import build_routes, coverage, focus_pair, linked, topic_gaps
from catforge_gtm.category_recheck import apply_review, candidates
from catforge_gtm.category_projection import read_differences
from catforge_gtm.category_reports import _limits
from catforge_gtm.pair_study import requested_topics

AXES = {"d": "可携带时间"}


def sample(sku, text):
    key = sku + "/R"
    return dict(demand={key: dict(need=dict(concern="续航"),
                                  response=dict(edges={"S": dict(role="直接回应", anchors=["E.1"])}))},
                reasons={"H": dict(standards=[key], refs=["E.1"])},
                standards={key: dict(codes=["d"])}, points={"S": dict(basis=["E.1"], name="供电方式")},
                passages={"E.1": dict(slot="E", text=text, evidence_id=sku)},
                sources={"E": dict(evidence_id=sku, kind="selling_point", description=text)})


def test_shared_route_keeps_local_evidence_and_review_state_separate():
    routes = {s: build_routes(s, sample(s, t), AXES) for s, t in (("a", "快充"), ("b", "可更换电池"))}
    a, b = routes.values()
    x, y = linked(a, b, "H", ["d"])
    assert (x["text"], y["text"]) == ("快充", "可更换电池")
    assert focus_pair(a, b, "续航如何", []) == coverage(routes, "a", "b", AXES)["d"]
    assert not focus_pair(a, b, "信号如何", [])
    assert not linked(a, b, "H2", ["d"]) and not linked(a, b, "H", ["another"])
    cards = {s: dict(reasons={"H": dict(factors=["d"])}) for s in routes}
    item = dict(inherited="未排入", decision="unknown", evidence_pair=None)
    graph = dict(products={"a": dict(peers={"b": dict(reasons={"H": item})})})
    row = read_differences(cards, graph, routes)["a", "b"]["H"]
    assert row["reference"]["left"]["sku"] == "a" and not row["evidence"]
    for state in ("待核", "撤回", "判读无效"):
        item["inherited"] = state
        assert "reference" not in read_differences(cards, graph, routes)["a", "b"]["H"]


def test_partial_query_only_warns_about_uncovered_conditions():
    pair = [{"text": "快充和换电"}, {"text": "快充"}]
    assert topic_gaps(pair, "快充和换电", ["快充", "换电"]) == "对方这段引文未直接说明「换电」"
    assert topic_gaps(pair, "续航", ["续航"]).startswith("双方")
    assert not topic_gaps(pair, "快充", ["快充", "换电"])


@pytest.mark.parametrize("fault", ["sku", "source", "text", "role", "anchor", "empty", "held"])
def test_no_cross_product_or_indirect_support(fault):
    p = sample("a", "快充")
    edge = p["demand"]["a/R"]["response"]["edges"]["S"]
    if fault == "held":
        p["held_links"] = {"R/S": ["直接回应", "比较前提"]}
    if fault == "source":
        p["sources"]["E"]["evidence_id"] = "other"
    if fault == "text":
        p["passages"]["E.1"]["text"] = "永不断电"
    if fault == "role":
        edge["role"] = "比较前提"
    if fault == "anchor":
        edge["anchors"] = []
    if fault == "empty":
        p["sources"] = {}
    assert not build_routes("b" if fault == "sku" else "a", p, AXES)


def test_topic_and_status_have_correct_scope():
    assert not requested_topics("宽幅电压")
    assert requested_topics("机身宽多少")
    assert "排序" not in _limits({"limits": ["unranked"]})


def test_recheck_pins_and_abstention():
    scope = SimpleNamespace(category_code="DEVICE", project_id="p", edition="v")
    cards = {"a": {"reasons": {"h": {"text": "外出工作更久"}}}}
    ref = dict(left={"text": "便携续航"}, right={"text": "持久续航"})
    diffs = {("a", "b"): {"h": {"reference": ref}}}
    key, _, _ = next(candidates(cards, diffs))
    raw = dict(category_code="DEVICE", project_id="p", version="v", manifest="c"*64,
               model="test", confidence="manufacturer_claims", review_status="candidate")
    for votes, expected in [(("同", "部"), "部分利益相通"), (("同", "同"), "同一主要利益"),
                            (("部", "异"), "暂不作同题比较"), (("疑", "同"), "暂不作同题比较")]:
        raw["votes"] = {key: votes}
        apply_review(scope, raw["manifest"], cards, diffs, raw)
        assert ref["status"] == expected and ref["review"]["key"] == key
    with pytest.raises(ValueError):
        apply_review(scope, "a"*64, cards, diffs, raw)
    ref["left"]["text"] = "替换"
    with pytest.raises(ValueError):
        apply_review(scope, raw["manifest"], cards, diffs, raw)


def test_context_prioritises_usage_over_shared_generic_word():
    a = build_routes("a", sample("a", "随身携带"), AXES)[0]
    b = build_routes("b", sample("b", "出行携带，可长时间供电"), AXES)[0]
    other = dict(b, label="长时间待机", concern="待机时长", text="长时间待机")
    assert focus_pair([a], [other, b], "出行携带的续航和长时间供电", [])[1] is b
