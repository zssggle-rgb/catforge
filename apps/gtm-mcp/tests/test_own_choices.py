import hashlib
import json
from types import SimpleNamespace as Obj

import pytest

from catforge_gtm.choices import ChoiceScope, Choices, add_own_choices
from catforge_gtm.semantic import Edition
from ops.export import export_own_choices


def test_approved_increment_joins_without_changing_prior_direction(tmp_path):
    grant = Obj(own=frozenset("AO"), competitors=frozenset("BCD"), evidence=True)
    catalog = Obj(grant=grant, products={k: Obj(sku=k, model=k) for k in "ABCDO"})
    edition = Edition(graph="g", version="v", entry="e", manifest_sha256="1"*64, review_status="approved")
    base = Choices(edition, frozenset("OBCD"), {("B", "O"): "old"})
    scope = ChoiceScope(instance="team", source_id="default", fact_manifest_hash="2"*64,
                        project_id="p", category_code="TEST", snapshot="3"*64, period="W")
    sub = scope.model_dump(include={"project_id", "category_code", "snapshot", "period"})
    release = Obj(metric_weekly_sha256="m", own_choices_sha256="4"*64, supplemental_own=set(),
                  supplemental_pool_own=frozenset())
    metrics = Obj(edition=Obj(version="v", release_sha256="r"), roster=[Obj(model_code="A", own=True, in_pool=False)])
    def source(k):
        return dict(sku=k, model=k, positioning=dict(evidence_id=k), priorities=[])
    def edge(b):
        decision = dict(kind="方案", task="安装", required="空间", preference="齐平", gain="省空间", tradeoff="容量")
        return dict(**sub, version="v", anchor="A", peer=b, decision=decision, types=["方案竞品"],
                    confidence="限定用途", route="任务", limits=["安装待核"], reason="适合小户型", channel=None,
                    quote=None, sources=dict(anchor=source("A"), peer=source(b)))
    approval = dict(decision="approved", reference="owner")
    graph = dict(schema="own-purchase-v1", status="approved", scope=sub, approval=approval, program="program",
                 metric_sha256="m", metric_version="v", metric_release_sha256="r", edges=list(map(edge, "BCD")),
                 index=dict(outgoing={"A": list("BCD")}, incoming={b: ["A"] for b in "BCD"}))
    args = (base, catalog, scope, metrics, release)
    result = add_own_choices(*args, graph)
    assert result.members == frozenset("OABCD") and result.edges["B", "O"] == "old" and len(base.edges) == 1
    assert ("B", "A") not in result.edges and result.edges["A", "B"].review_status == "已批准发布"
    grant.competitors |= {"X"}
    catalog.products["X"] = Obj(sku="X", model="X")
    catalog.in_pool = {"X": True}
    for key, product in catalog.products.items():
        product.brand = key
    release.supplemental_competitors = frozenset("X")
    payload = dict(schema="peer-purchase-v1", version="v", scope=sub,
                   approval=dict(approval, report_sha256="r", relations_sha256="q"),
                   edges=[dict(edge(k), anchor="X", sources=dict(anchor=source("X"), peer=source(k)))
                          for k in "OBC"],
                   index=dict(outgoing={"X": list("OBC")}, incoming={k: ["X"] for k in "OBC"}))
    merged = add_own_choices(*args, dict(graph, peer_increment=payload))
    assert merged.edges["X", "O"].rationale.peer.sku == "O"
    assert ("O", "X") not in merged.edges and merged.edges["A", "D"].peer == "D"
    for change in (dict(index={}), dict(approval=dict(approval, decision="pending")),
                   dict(edges=payload["edges"] * 2), dict(version="other"),
                   dict(edges=[dict(payload["edges"][0], peer="A", anchor="O")])):
        with pytest.raises(ValueError):
            add_own_choices(*args, dict(graph, peer_increment=dict(payload, **change)))
    for kwargs in (dict(status="pending"), dict(metric_version="old"), dict(edges=graph["edges"][:2]),
                   dict(index={}), dict(edges=graph["edges"] * 2), dict(edges=[edge("O")])):
        with pytest.raises(ValueError):
            add_own_choices(*args, dict(graph, **kwargs))
    # The same approved batch must yield the same directed evidence after a role correction.
    batch = dict(payload, edges=[dict(edge(k), anchor="X", sources=dict(anchor=source("X"), peer=source(k)))
                                 for k in "BCD"],
                 index=dict(outgoing={"X": list("BCD")}, incoming={k: ["X"] for k in "BCD"}))
    prior = add_own_choices(*args, dict(graph, peer_increment=batch))
    release.supplemental_pool_own, release.supplemental_competitors = frozenset("X"), frozenset()
    with pytest.raises(ValueError):
        add_own_choices(*args, dict(graph, peer_increment=batch))
    grant.own |= {"X"}
    grant.competitors -= {"X"}
    metrics.roster.append(Obj(model_code="X", own=True, in_pool=True))
    assert add_own_choices(*args, dict(graph, peer_increment=batch)).edges == prior.edges
    with pytest.raises(ValueError):
        add_own_choices(*args, dict(graph, peer_increment=payload))
    with pytest.raises(ValueError):
        add_own_choices(*args, graph)
    metrics.roster.pop()
    grant.own -= {"X"}
    grant.competitors |= {"X"}
    release.supplemental_pool_own = frozenset()
    release.supplemental_own = {"A"}
    with pytest.raises(ValueError, match="任务证据"):
        add_own_choices(*args, graph)
    (tmp_path / "choice").mkdir()
    (tmp_path / "choice/review.json").write_bytes(b"{}")
    graph["choice_sha256"] = hashlib.sha256(b"{}").hexdigest()
    raw = json.dumps(graph).encode()
    (tmp_path / "TEST.json").write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    manifest = tmp_path / "current.json"
    manifest.write_text(json.dumps(dict(approval=approval, program="program", status="approved", categories={"TEST": sha})))
    plan = dict(category="TEST", metric_release_sha256="r", own_choices=str(manifest),
                own_choices_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest())
    assert export_own_choices(plan, tmp_path, vars(release)) == sha
    (tmp_path / "TEST.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        export_own_choices(plan, tmp_path, vars(release))
