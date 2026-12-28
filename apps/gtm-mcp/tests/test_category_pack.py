"""No factory calls. Build a complete tiny content-addressed pack, then exercise the service."""
import asyncio
import hashlib
import json
from dataclasses import replace

import pytest

from catforge_gtm.catalog import Grant
from catforge_gtm.categories import RoutingError
from catforge_gtm.category_pack import LAYERS, configured
from catforge_gtm.category_projection import _materials
from catforge_gtm.category_reports import _directions, _pair_context, enrich
from catforge_gtm.expert_dispatch import CategoryImpact, CategoryPair, CategoryProfile, dispatch
from catforge_gtm.public_contract import Pair, Scope, Single
from catforge_gtm.public_report import Document
from catforge_gtm.public_api import public_application
from catforge_gtm.public_legacy import IMPACT
from catforge_gtm.market import read_market_map
from test_categories import samples
from test_public_api import ask, session

CODE = "REFRIGERATOR"


def test_comparison_authorization_is_separate_from_catalog_and_monitoring():
    from catforge_gtm.catalog import Catalog, Product, canonical_hash
    from catforge_gtm.category_pack import _query_catalog

    base = Catalog(Grant(own={"a"}, evidence=True), {"a": Product(sku="a", model="a", node="N")})
    members = {"b": dict(model="M", brand="B", own=False, in_pool=False, evidence="0"*64, weekly=[])}
    board = dict(tracking=dict(main=dict(b=[])), scope={"category_code": "TV"},
                 comparison_members=members, comparison_approval="1"*64, comparison_evidence="2"*64)
    with pytest.raises(ValueError):
        _query_catalog(base, board, [])
    board["comparison_digest"] = canonical_hash([board["scope"], "1"*64, "2"*64, members])
    extended = _query_catalog(base, board, [])
    assert "b" not in base.products and "b" in extended.grant.competitors
    assert extended.products["b"].source == "market_comparison" and not extended.in_pool["b"]
    with pytest.raises(ValueError):
        _query_catalog(base, dict(board, query_members=members, approval="3"*64), [])
    members["b"]["model"] = "tampered"
    with pytest.raises(ValueError):
        _query_catalog(base, board, [])


def test_reviewed_parameter_keeps_image_origin_without_relabeling_other_fields():
    fields = {"a": dict(field="capacity", raw="5.00", evidence_id="model_point_comparison_image:81:capacity"),
              "b": dict(field="type", raw="x", evidence_id="dim:A:type")}
    basis = dict(sources={}, audiences={}, parameters=fields)
    checked, other = _materials(basis, "public.dim")
    assert (checked.source, checked.raw_row_id, checked.value) == ("model_point_comparison_image", "81", "5.00")
    assert (other.source, other.raw_row_id) == ("public.dim", None)
    for invalid in ("0:capacity", "81:type", "81", "x:capacity"):
        fields["a"]["evidence_id"] = "model_point_comparison_image:" + invalid
        with pytest.raises(ValueError):
            list(_materials(basis, "public.dim"))


def _file(path, data):
    raw = json.dumps(data, ensure_ascii=False).encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _profile(sku, model):
    q = sku + "/R1"
    passage = dict(text="柜门齐平", slot="E1", evidence_id="source-" + sku)
    reason = dict(text="嵌入后不凸出", role="核心", refs=["E1.1"], standards=[q])
    source = dict(evidence_id=passage["evidence_id"], slot=1, row_id=1, kind="selling_point",
                  title="平嵌", description=passage["text"])
    audience = dict(evidence_id="people-" + sku, slot=2, row_id=1, kind="audience_text",
                    title="装修家庭", description="装修家庭")
    point = dict(name="平嵌", benefit="嵌入后不凸出", basis=["E1.1"], parameters=["P.width"])
    need = dict(question="能否齐平", concern="齐平安装", scene="装修", task="安装")
    response = dict(edges={"S1": {"role": "直接回应"}}, state="有厂家依据")
    return dict(identity=dict(sku=sku, model=model, brand="销售品牌" + sku), source_sha256="a"*64,
                reasons={"H1": reason}, sources={"E1": source}, passages={"E1.1": passage},
                points={"S1": point}, audiences={"E2": audience}, parameters={
                    "P.width": dict(field="width", raw="600", evidence_id="width-" + sku)},
                demand={q: dict(need=need, response=response)}, standards={
                    q: dict(question="能否齐平", compare="能否和橱柜齐平", codes=["VD"])})


def _pack(tmp_path, snap, monkeypatch, *, bad_scope=False, foreign=False, anchored=False, scoped=False):
    scope = dict(category_code=snap.scope.category_code, project_id=snap.scope.project_id, version="demo")
    if not snap.knowledge.parameter_source:
        snap.knowledge.parameter_source = "fixture.dim"
    graphs = {k: {"scope": scope} for k in LAYERS}
    profiles = {k: _profile(k, snap.catalog.products[k].model) for k in ("A", "B", "X", "peer-0")}
    if anchored:
        for k, p in profiles.items():
            p["demand"][k + "/R1"]["response"]["edges"]["S1"]["anchors"] = ["E1.1"]
    members = {k: dict(segment="seg") for k in (*profiles, "peer-1")}
    graphs["markets"].update(schema="category-segments-v1", members=members, segments={"seg": {"name": "示例"}})
    if bad_scope:
        graphs["markets"]["scope"] = {**scope, "category_code": "TV"}
    graphs["values"].update(schema="category-values-v1", drivers={"VD": {"name": "齐平安装"}})
    graphs["basis"].update(schema="driver-basis-v2", profiles=profiles, topics={"T": {"name": "橱柜齐平"}},
                           catalogue={"VD": "齐平安装"})
    people = {k: dict(source_sha256=p["source_sha256"], audiences={"E2": dict(
        source=p["audiences"]["E2"], codes=["ND"], quotes={"ND": "装修家庭"})}) for k, p in profiles.items()}
    graphs["needs"].update(schema="category-needs-v1", products=people,
                          questions={k + "/R1": dict(codes={"audiences": ["ND"] if k == "A" else [],
                              "scenes": ["NS"], "tasks": ["NT"]}) for k in profiles},
                          catalogue={"audiences": {"ND": {"name": "装修群体"}}, "scenes": {"NS": {"name": "装修"}},
                                     "tasks": {"NT": {"name": "安装"}}})
    roles = {k: dict(segment="seg", fields={"T": dict(level="lead", reasons=["H1"], direct=["VD"])})
             for k in profiles}
    graphs["roles"].update(schema="market-core-base-v1", products=roles, markets={})
    graphs["claims"].update(schema="checked-claims-v2", catalogue={}, comparisons={}, slots={})
    graphs["emerging"].update(schema="emerging-supply-v1", groups={})
    peers = {k: [] for k in profiles}
    peers["A"] = [dict(sku="X", kinds=["price"])]
    peers["X"] = [dict(sku="B", kinds=["functional"])]
    main = {k: [] for k in profiles}
    main["A"] = [dict(sku=k, rank=i, same=False, joint=[], covered=[], other=["T"], backup=[], close=["W3", "W4"],
                      current=True, persistent=True, unknown=[]) for i, k in enumerate(("peer-0", "X"), 1)]
    main["X"] = [{**main["A"][0], "sku": "B"}]
    main["A"][1]["comparison_note"] = "同容量，门型不同"
    nodes = {k: dict(model=p["identity"]["model"], segment="seg") for k, p in profiles.items()}
    graphs["peers"].update(schema="category-purpose-peers-v3", peers=peers, nodes=nodes, confidence="候选",
                          tracking=dict(main=main, weeks=["W1", "W2", "W3", "W4"]))
    graphs["differences"].update(schema="peer-contrast-v2", products={"A": {
        "peers": {"X": {"reasons": {"H1": dict(decision="unknown", evidence_pair=None)}}}}})
    files = {k + ".json": _file(tmp_path / (k + ".json"), v) for k, v in graphs.items() if k != "snapshot"}
    products = {k: dict(profile_state="partial", market="seg", source=p["source_sha256"], topics=["T"],
                        limits=["unpaired"], reasons={"H1": dict(factors=["VD"], refs=["E1.1"])},
                        outgoing=[item["sku"] for item in main[k]]) for k, p in profiles.items()}
    if scoped:
        for sku, row in products.items():
            disputed = ["H1"] if sku == "X" else []
            row.update(decision_support={"H1": ["S1"]}, decision_holds=[],
                       evidence_scope=dict(version=1, source=row["source"], sku=sku, closed=False,
                           fields=[], slots=[], holds=[], disputed=disputed, background=[],
                           compare_only=disputed, priority=[] if disputed else ["H1"],
                           paths={"R1": {"S1": {"E1.1": ["H1"]}}}))
    root = graphs["snapshot"]
    root.update(schema="category-snapshot-v1", edition="c"*64, products=products, review_status="candidate",
                coverage=dict(market_only=["peer-1"], roster=len(members), profiles=len(products)),
                assets={k: {"files": {"graph": files[k + ".json"]}} for k in LAYERS - {"snapshot"}})
    if foreign:
        products["A"]["source"] = "d"*64
    files["snapshot.json"] = _file(tmp_path / "snapshot.json", root)
    path = tmp_path / "manifest.json"
    digest = _file(path, dict(schema="category-expert-v1", edition=root["edition"], files=files, **scope))
    monkeypatch.setenv("CATFORGE_CATEGORY_PACK", str(path))
    monkeypatch.setenv("CATFORGE_CATEGORY_PACK_SHA256", digest)
    return path, digest


def test_pinned_evidence_comparison_and_priority(tmp_path, monkeypatch):
    from catforge_gtm.business_priority import core_proofs
    original = samples()
    _pack(tmp_path, original[CODE], monkeypatch, anchored=True, scoped=True)
    pack = configured(original)[CODE].category_pack
    assert pack.purchase_contexts["X"].reasons["H1"].role == "待核"
    assert not core_proofs(pack, "X")
    proof, = core_proofs(pack, "A")
    assert (proof.ref, proof.standard, proof.point) == ("E1.1", "A/R1", "S1")


def test_immutable_isolated_projection_and_roles(tmp_path, monkeypatch):
    original = samples()
    src = original[CODE]
    _pack(tmp_path, src, monkeypatch)
    snapshots = configured(original)
    snap = snapshots[CODE]
    assert configured(snapshots) is snapshots and snap.version != src.version
    assert snapshots["RANGE_HOOD"] is original["RANGE_HOOD"]
    assert snap.weekly_edition is src.weekly_edition and snap.catalog.retail is src.catalog.retail
    assert snap.catalog.products["X"].brand == "销售品牌X" and src.catalog.products["X"].brand == "样例竞品"
    assert snap.rankings.pairs["A", "X"].rank == 2 and ("A", "peer-0") not in snap.rankings.pairs
    assert "peer-0" not in snap.catalog.products
    assert read_market_map(snap).members[0].market == "示例"
    assert "对方依据不足" in _pair_context(snap, "A", "X")[1][0][1]
    for sku in ("A", "X"):
        snap.category_pack.routes[sku] = [dict(sku=sku, axes=["VD"], point="S1", title="柜门齐平",
                                                label="平嵌", concern="齐平安装", text="柜门齐平",
                                                reasons=["H1"], ref="E1.1", standard=sku + "/R1",
                                                evidence_id="source-" + sku)]
    pair = dispatch(snapshots, CategoryPair(own="A", competitor="X", category_code=CODE,
                    prompt="顾客在意齐平安装，两款怎么选？", plan=True, with_evidence=True, compact=True,
                    view="competitive_comparison"))
    assert "选购取舍" in pair.manager_report and all(x.startswith("建议") for x in pair.next_checks)
    assert [r["sku"] for r in pair.record["category"]["requested"]] == ["A", "X"]
    assert "主要跟踪第1位" in _directions(snap.category_pack, "B", "X")
    assert "指定比较" in _directions(snap.category_pack, "A", "B")
    brief = dispatch(snapshots, CategoryImpact(own="A", view="both", compact=True, plan=True,
                     prompt="本款的主要竞品有哪些？", with_evidence=True))
    assert "第2位" in brief.manager_report and "尚无共同主打" in brief.manager_report
    assert "peer-0" not in brief.model_dump_json() and brief.record["category"]["primary"] == ["X"]
    for sku in ("A", "B"):
        q = CategoryProfile(sku=sku, profile_type="consumer_demand", category_code=CODE)
        demand = dispatch(snapshots, q).demand
        need, = demand.needs
        assert need.role == "核心选购因素" and need.scenes[0].tags[0].code == "NS"
        assert bool(need.audiences) == (sku == "A")
    (tmp_path / "grounding.json").write_text("{}")
    with pytest.raises(ValueError):
        snap.check_current()
    src.check_current()


def test_manufacturer_only_reason_has_no_fabricated_purchase_link():
    from types import SimpleNamespace
    from catforge_gtm.category_projection import _materials, _profile as project
    from catforge_gtm.semantic import Profile

    source = _profile("A", "sample")
    source["reasons"]["H1"]["standards"] = []
    for ambiguous in (False, True):
        if ambiguous:
            source["points"]["S2"] = dict(source["points"]["S1"])
        target = Profile()
        project(target, SimpleNamespace(sku="A", node="sku-a"), source, {}, "market", {},
                list(_materials(source, "fixture.dim")))
        assert ("A/H1" in target.definitions) == (not ambiguous)
        assert not any(e.name == "本题回应产品分组" for e in target.relations)


def test_registry_routes_authorized_scopes_and_rolls_back(tmp_path, monkeypatch):
    first = samples()[CODE]
    other = "WASHER"
    second = replace(first, scope=first.scope.model_copy(update={"category_code": other, "instance": "other"}),
                     knowledge=replace(first.knowledge, parameter_source="fixture.second"))
    original = {CODE: first, other: second}
    entries = []
    for code, snap in original.items():
        folder = tmp_path / code
        folder.mkdir()
        with monkeypatch.context() as local:
            path, digest = _pack(folder, snap, local)
        entries.append(dict(project_id=snap.scope.project_id, category_code=code, instance=snap.scope.instance,
                            source_id=snap.scope.source_id, edition="c"*64,
                            parameter_source=snap.knowledge.parameter_source,
                            pack=dict(path=str(path), sha256=digest)))

    def select(name, rows):
        path = tmp_path / name
        digest = _file(path, dict(schema="category-registry-v1", entries=rows))
        monkeypatch.setenv("CATFORGE_CATEGORY_REGISTRY", str(path))
        monkeypatch.setenv("CATFORGE_CATEGORY_REGISTRY_SHA256", digest)

    select("both", entries)
    active = configured(original)
    assert configured(active) is active and active[CODE].version != active[other].version
    params = [m for m in active[other].catalog.materials["A"] if m.kind == "parameter"]
    assert params and {m.source for m in params} == {"fixture.second"}

    async def run():
        app = public_application(original, "fixture")
        async with app.router.lifespan_context(app):
            async with session(app, "1.3") as (client, _, _):
                for code in original:
                    report = await ask(client, IMPACT, own="A", view="both", category_code=code)
                    assert report["version"] == active[code].version
    asyncio.run(run())
    for wrong in (dict(pack=entries[0]["pack"]), dict(edition="0"*64), dict(parameter_source="other"),
                  dict(instance="untrusted"), dict(source_id="wrong"), dict(project_id="wrong"),
                  dict(category_code=CODE), dict(review=entries[0]["pack"])):
        select("wrong", [entries[0], dict(entries[1], **wrong)])
        with pytest.raises(ValueError):
            configured(original)
        active[CODE].check_current()
    select("first", entries[:1])
    rollback = configured(original)
    assert rollback[other] is second and rollback[CODE].version == active[CODE].version
    with pytest.raises(ValueError):
        configured(active)
    monkeypatch.setenv("CATFORGE_CATEGORY_PACK", entries[0]["pack"]["path"])
    monkeypatch.setenv("CATFORGE_CATEGORY_PACK_SHA256", entries[0]["pack"]["sha256"])
    with pytest.raises(ValueError):
        configured(original)


def test_default_and_explicit_12_stay_separate(tmp_path, monkeypatch):
    original = samples()
    _pack(tmp_path, original[CODE], monkeypatch)

    async def run():
        app = public_application(original, "fixture")
        async with app.router.lifespan_context(app):
            async with session(app) as (c, _, _):
                legacy = await ask(c, IMPACT, competitor="X", category_code=CODE)
                assert legacy["schema_version"] == "1.2"
            async with session(app, "1.3") as (c, _, _):
                args = dict(own="A", view="both", category_code=CODE)
                brief = await ask(c, IMPACT, **args)
                full = await ask(c, IMPACT, **args, detail="full", version=brief["version"],
                                 analysis_id=brief["analysis_id"])
                assert full["analysis_id"] == brief["analysis_id"]
                assert full["data"]["related_competitors"][0]["brand"] == "销售品牌X"
                assert full["data"]["relations"]["rankings"][0]["own_rank"] == 2
                assert "peer-0" not in json.dumps(full)
                assert (await ask(c, IMPACT, own="B", category_code=CODE))["data"]["related_competitors"] == []
            (tmp_path / "basis.json").write_bytes(b"bad")
            async with session(app, "1.2") as (c, _, _):
                assert await ask(c, IMPACT, competitor="X", category_code=CODE) == legacy
    asyncio.run(run())


def test_conditional_explanations_and_requested_rank(tmp_path, monkeypatch):
    original = samples()
    _pack(tmp_path, original[CODE], monkeypatch)
    snapshots = configured(original)
    snap = snapshots[CODE]
    req = CategoryImpact(own="A", view="both", compact=True, plan=True,
                         prompt="样例-冰箱-X在样例-冰箱-A的竞品榜排第几？", with_evidence=True)
    brief = dispatch(snapshots, req)
    assert brief.focus == "rankings" and brief.subjects == ("样例-冰箱-A", "样例-冰箱-X")
    assert "样例-冰箱-X列第2位" in brief.sections[0].body
    assert "样例-冰箱-A在本次查询范围内未见名次" in brief.sections[0].body
    for kind in ("product_definition", "consumer_demand"):
        q = CategoryProfile(sku="A", profile_type=kind, prompt="本款画像", compact=True, plan=True)
        result = dispatch(snapshots, q)
        assert "/category" in result.evidence_paths
    doc = enrich(snap, Single(own="A"), Document("产品", "定位", Scope(category_code=CODE)))
    assert doc.sources[0].id == "CG" and doc.partial
    assert doc.sections[0].table.rows[0][-1] == "柜门齐平"
    pair = enrich(snap, Pair(own="A", competitor="X"), Document("比较", "条件", Scope(category_code=CODE)))
    assert "第2位" in pair.summary and "依据不足" in pair.findings[-1].text
    from catforge_gtm.category_reports import _tracking
    tracking = snap.category_pack.cards["A"]["tracking"]["X"]
    text = _tracking(snap.category_pack, dict(tracking, same_segment=None))
    assert "同容量，门型不同" in text and "跨细分市场" not in text
    with pytest.raises(RoutingError):
        dispatch(snapshots, CategoryImpact(competitor="X", own_skus=["X"], compact=True,
                                           prompt="反查", plan=True))


@pytest.mark.parametrize("fault", ["digest", "missing", "scope", "edition", "permission", "link", "partial", "changed"])
def test_reject_mixed_releases(tmp_path, monkeypatch, fault):
    monkeypatch.delenv("CATFORGE_CATEGORY_PACK", raising=False)
    monkeypatch.delenv("CATFORGE_CATEGORY_PACK_SHA256", raising=False)
    snapshots = samples()
    assert configured(snapshots) is snapshots
    snap = snapshots[CODE]
    path, digest = _pack(tmp_path, snap, monkeypatch, bad_scope=fault == "scope", foreign=fault == "edition")
    if fault == "digest":
        monkeypatch.setenv("CATFORGE_CATEGORY_PACK_SHA256", "0"*64)
    elif fault == "missing":
        (tmp_path / "claims.json").unlink()
    elif fault == "permission":
        snap.catalog.grant = Grant(own={"A"}, evidence=False)
    elif fault == "link":
        original = tmp_path / "snapshot.json"
        moved = original.rename(tmp_path / "copy")
        original.symlink_to(moved)
    elif fault == "partial":
        monkeypatch.delenv("CATFORGE_CATEGORY_PACK")
    elif fault == "changed":
        (tmp_path / "emerging.json").write_text("[]")
    with pytest.raises(ValueError):
        configured(snapshots)
