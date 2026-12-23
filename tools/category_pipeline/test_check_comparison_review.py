from types import SimpleNamespace

import pytest

from catforge_gtm.category_grounding import build_routes
from catforge_gtm.category_projection import read_differences
from check_comparison_review import check_release
from export_comparison_review import export


def material(s):
    key = s + "/R"
    return dict(demand={key: dict(need=dict(concern="续航"),
                                  response=dict(edges={"S": dict(role="直接回应", anchors=["E.1"])}))},
                reasons={"H": dict(standards=[key], refs=["E.1"])},
                standards={key: dict(codes=["d"])}, points={"S": dict(basis=["E.1"], name="供电方式")},
                passages={"E.1": dict(slot="E", text="快充", evidence_id=s)},
                sources={"E": dict(evidence_id=s, kind="selling_point", description="快充")})


def test_reconstruct_paths_and_reject_tampering():
    profiles = {s: material(s) for s in "ab"}
    routes = {s: build_routes(s, p, {"d": ""}) for s, p in profiles.items()}
    cards = {s: dict(reasons={"H": dict(text="续航", factors=["d"])}, tracking={"b": {}}) for s in profiles}
    item = dict(inherited="未排入", decision="unknown", evidence_pair=None)
    graph = dict(products={"a": dict(peers={"b": dict(reasons={"H": item})})})
    diffs = read_differences(cards, graph, routes)
    p = SimpleNamespace(cards=cards, differences=diffs, edition="x", digest="y", check_digest="c")
    snap = SimpleNamespace(category_pack=p, catalog=SimpleNamespace(grant=SimpleNamespace(own={"a"})),
                           scope=SimpleNamespace(category_code="test", project_id="z"), version="v")
    assert len(export(snap)["jobs"]) == 1
    assert check_release(snap, profiles, graph)["pending"] == [["a", "b"]]
    ref = diffs["a", "b"]["H"]["reference"]
    ref.update(status="部分利益相通", review={"votes": ["同", "部"]})
    assert check_release(snap, profiles, graph)["counts"]["current_own"] == 1
    for field in ("text", "sku", "evidence_id"):
        saved = ref["right"][field]
        ref["right"][field] = "unrelated"
        with pytest.raises(ValueError):
            check_release(snap, profiles, graph)
        ref["right"][field] = saved
    ref["review"]["votes"] = ["同", "疑"]
    with pytest.raises(ValueError):
        check_release(snap, profiles, graph)
