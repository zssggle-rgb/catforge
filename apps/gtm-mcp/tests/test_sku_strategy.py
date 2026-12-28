"""Synthetic evidence and ledgers. No external services or commercial material."""
from decimal import Decimal as D
import hashlib
from types import SimpleNamespace as Obj

import pytest

from catforge_gtm.catalog import canonical_hash
from catforge_gtm.competition_metrics import Ledger, Trade, thresholds
from catforge_gtm.sku_brief import Bundle, Entry, product_context, read_brief, validate_entry
from catforge_gtm.sku_evidence import adjacent, contrasts, specs
from catforge_gtm.sku_market import market
from catforge_gtm.sku_trading import roles, standing
from ops.sku_decisions import compile_choices
from ops.sku_editor import integrate


def trade(sku, units, price, *, gap=None, **update):
    data = dict(sku=sku, previous=90, current=units, latest=units // 4, previous_price=100,
                price=price, price_change=price-100, growth_pct=None, previous_gap=-1,
                gap=100-price if gap is None else gap, latest_gap=100-price, peak_excluded=units//2,
                pressure="no_sustained_signal", missing=[], weekly_units=[20]*6+[40, 20],
                weekly_prices=[price]*8)
    return Trade(**dict(data, **update))


def ledger(*peers):
    own = trade("A", 100, 100)
    cases = list(thresholds(Obj(revenue=D(10000), average_cny=D(100), units=100), peers))
    return Ledger(channel="商场", weeks=[f"26W{i:02}" for i in range(1, 9)], trades=[own, *peers],
                  samples=(), peak_week="26W07", peak_pct=40, peer_units=None, largest_brand=None,
                  brand_units=None, brand_pct=None, scenarios=cases)


def role(sku, both):
    return Obj(sku=sku, direct=both, reverse_direct=both, forward=[1, 2], reverse=[1, 2],
               reasons=[], shared=["主张"], distinct=[], forward_rank=None, reverse_rank=None)


def test_product_and_sales_order_are_independent_and_reproducible():
    peers = [trade("B", 8, 95), trade("C", 125, 95, peak_excluded=45), trade("D", 200, 130)]
    snapshots = []
    for batch in (peers, list(reversed(peers))):
        book = ledger(*batch)
        obs, *_ = market(book)
        group = Obj(price_volume_analysis=book, competitor_roles=[role(t.sku, 2 if t.sku == "B" else 1)
                                                                for t in batch])
        snapshots.append(list(roles(group, obs)))
        assert len([v for v in book.scenarios if v.price == 95]) == 2
        assert "所选4款" in standing(book)
    assert snapshots[0] == snapshots[1]
    top, *rest = snapshots[0]
    assert top.sku == "C" and "反而领先" in top.implication and "反转" in top.comparison
    assert "106 台" in top.implication and "增加6 台" in top.implication
    assert [r.sku for r in rest if r.product == "核心产品对手"] == ["B"]


def test_decreasing_absolute_demand_and_missing_weeks_do_not_trigger_watch():
    watch = trade("B", 80, 95, pressure="watch")
    obs, decision, _ = market(ledger(watch))
    assert obs[0].role == "双方回落" and "连续承压" not in decision
    sparse = trade("B", 105, 90, missing=["26W01"], pressure="watch", weekly_units=[10, 20])
    book = ledger(sparse)
    assert market(book)[0][0].priority != 0
    assert not any(s.comparison_sku for s in book.scenarios)
    assert "暂缓" in market(book)[1]


def evidence_sample():
    book = ledger(trade("B", 150, 80))
    products = [Obj(sku="A", lead=["防尘"]), Obj(sku="B")]
    def param(v, field="depth", boundary="机身"):
        return Obj(kind="parameter", field=field, label="深度", value=v, boundary=boundary, evidence_id=v)
    def card(seg):
        return dict(segment=seg, limits=[], fields={"K": {"level": "lead"}})
    def weeks(sku):
        return [Obj(sku=sku, channel=book.channel, week=w, quantity=D(20 if i < 4 else 32),
                    amount=D(20 if i < 4 else 32)*90) for i, w in enumerate(book.weeks)]
    cards = {s: card("2" if s == "F" else "1") for s in "ABCDEF"}
    pack = Obj(edition="graph", cards=cards, topics={"K": "防尘"},
               decision_sources={"A": [param("450"), param("1", "x"), param("2", "x")],
                                 "B": [param("413")], "E": [param("444")]})
    grant = Obj(evidence=True, own={"A"}, competitors=set("BCDF"))
    retail = {s: weeks(s) for s in cards}
    retail["D"].pop()
    catalog = Obj(grant=grant, retail=retail, products={s: Obj(brand="品牌", model=s) for s in cards})
    snap = Obj(category_pack=pack, catalog=catalog, knowledge=Obj(parameters={"depth": {"unit": "mm"}}))
    return snap, products, book


def test_only_comparable_parameters_and_authorised_observations():
    snap, products, book = evidence_sample()
    assert not specs(snap, "E")
    values = {p.sku: specs(snap, p.sku) for p in products}
    assert [c.difference for c in contrasts(products, values)] == [37]
    assert len(values["A"]) == 1 and values["A"][0].display() == "450mm"
    values["B"] = (values["B"][0].model_copy(update={"boundary": "含把手"}),)
    assert not list(contrasts(products, values))
    outside = adjacent(snap, products, book)
    assert {p.sku for p in outside} == {"C", "F"}
    assert all("同档销量增长" not in p.reasons for p in outside if p.sku == "F")
    assert [t.sku for t in book.trades] == ["A", "B"]
    snap.catalog.grant.evidence = False
    assert not adjacent(snap, products, book) and not specs(snap, "A")


def plan():
    claims = {f"P{n}.H{i}": ["核心", [feat], text, [text]] for n in range(3)
              for i, feat, text in ((1, "干燥", "运行结束后自动干燥"), (2, "抑菌", "储存期间持续抑菌"))}
    related = {f"P0.H{i}": [f"P1.H{i}", f"P2.H{i}"] for i in (1, 2)}
    first = {"主推": "P0.H1", "守住": "P0.H2", "补强": ["P1.H1"],
             "逐项": {k: ["多久？", "保管", v, "观察表面", "关注关机后状态"] for k, v in related.items()}}
    matches = {"对照": related, "共同": [["干燥", "P0.H1", related["P0.H1"]]]}
    advice = {"借鉴": {"P1.H1": "增加干燥"}, "组合": [["P0.H1", "P0.H2", "检查关机后的存放条件"]]}
    review = {"专题": "P0.H2", "组合": [0], "组合对照": {"0": [["P1.H1", "P1.H2"], ["P1.H1", "P2.H2"]]},
              "同一结果": related, "本款已具备": ["P1.H1"], "激活": ["P0.H2"]}
    return claims, [first, matches, advice, {}, review, {}]


def compile_sample(claims, notes):
    brief, rejected = compile_choices("a"*64, claims, notes, "mock")
    assert not rejected
    return brief


def test_only_one_compatible_competitor_can_answer_both_needs():
    claims, notes = plan()
    rows = compile_sample(claims, notes).rows
    assert [r.refs for r in rows if r.kind == "组合"] == [("P0.H1", "P0.H2", "P1.H1", "P1.H2")]
    assert "补强" not in {r.kind for r in rows} and "门槛" in {r.kind for r in rows}
    assert {r.refs[0] for r in rows if r.kind == "体验"} == {"P0.H2"}
    notes[4].update({"专题": "P0.H1", "不同对象": {"P0.H1": ["P2.H1"]}})
    claims["P1.H1"][3].append("仅在经济模式")
    claims["P1.H2"][3].append("仅在强力模式")
    rows = compile_sample(claims, notes).rows
    assert not any(r.kind in ("组合", "门槛") for r in rows)
    assert {r.refs[0] for r in rows if r.kind == "体验"} == {"P0.H1"}


def test_editor_checks_pair_quotes_scope_and_replay(monkeypatch, tmp_path):
    claims, notes = plan()
    brief = compile_sample(claims, notes)
    context = {"P1": {"参数": [["深度", "413mm", "机身"]]}}
    source = dict(claims=claims, context=context)
    def ask(_, payload):
        assert payload["比较"] == context
        refs = ["P0.H1", "P1.H1", "运行结束", "自动干燥"]
        return {"结论": [["专题", "如何保持干燥", "P1同样有自动干燥", "核实存放时间", *refs],
                       ["行动", "改款", "如有积水", "研究排水路径", *refs],
                       ["定位", "杜绝水渍", "无法证明", "研究", *refs[:-1], "伪造引文"]]}
    item, _, bad = integrate(brief, source, notes, ask)
    assert len(bad) == 1 and item.binding == canonical_hash(context)
    assert [r.kind for r in item.rows[-2:]] == ["专题", "行动"]
    raw = Bundle(items={item.identity:item}).model_dump_json().encode()
    path = tmp_path/"review.json"
    path.write_bytes(raw)
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS", str(path))
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", hashlib.sha256(raw).hexdigest())
    facts = {k: Obj(prominence=p, features=f, statement=t, passages=q) for k, (p, f, t, q) in claims.items()}
    assert read_brief(item.identity, facts, context) == item
    assert read_brief(item.identity, facts, {"P1": {}}) is None
    assert product_context(Obj(products=[Obj(sku="A", operations=[], core=[])], context=None,
                               competitor_roles=[])) == {"P0": {"参数": [], "操作": [], "核心": []}}


@pytest.mark.parametrize("text", ["全网销量第一", "节省90元", "模拟泄漏", "P2也具备", "实测效果"])
def test_review_does_not_introduce_unverified_assertions(text):
    claims, _ = plan()
    with pytest.raises(ValueError):
        validate_entry(Entry(kind="专题", title="评审", judgment=text, action="观察",
                             refs=["P0.H1", "P1.H1"]), claims)


def test_document_binds_one_review_to_a_real_channel_and_degrades_without_it(tmp_path, monkeypatch):
    from catforge_gtm import sku_report
    from catforge_gtm.benefit_alignment import Proof
    from catforge_gtm.sku_competition import Item, Role, Selling, Study

    claims, notes = plan()
    source = compile_sample(claims, notes)
    snap, _, book = evidence_sample()
    snap.weekly_edition = Obj(version="week")
    names = ("本款", "本地竞品", "同档竞品")
    products = []
    for k, name in zip("ABC", names, strict=True):
        snap.catalog.products[k] = Obj(sku=k, model=name, brand=None)
        products.append(Item(sku=k, name=name, lead=[], core=[], operations=[], unresolved=0))
    facts = {k: Proof(sku="ABC"[int(k[1])], reason=k[3:], prominence=p, features=f, statement=t,
                      passages=q, questions=[], quotes=[k], basis="原句")
             for k, (p, f, t, q) in claims.items()}
    links = [Role(sku=k, primary="专项", secondary=[], reasons=[], forward_rank=None, reverse_rank=None,
                  selection="指定", relation=None, shared=[], distinct=[], overlap_pct=None, direct=0,
                  partial=0, reverse_direct=0, reverse_count=0, forward=[], reverse=[]) for k in "BC"]
    raw = Study(graph_version="g", board_version="r", selection="指定", products=products, competitor_roles=links,
                price_volume_analysis=ledger(book.trades[1], trade("C", 120, 92)),
                selling_point_analysis=Selling(values=[], bundles=[], unique=0, supports=0,
                                               common=[], shared_features=[]), evidence_index={})
    monkeypatch.setattr(sku_report, "study", lambda *args, **kwargs: raw)
    monkeypatch.setattr(sku_report, "materials", lambda *_: (source.identity, facts))
    data = dict(context=product_context(raw), claims=claims)

    def ask(_, payload):
        first = ["P0.H1", "P1.H1", "自动干燥", "自动干燥"]
        second = ["P0.H2", "P2.H2", "持续抑菌", "持续抑菌"]
        return {"结论": [["定位", "日常存放", "P1也能在运行后干燥", "面向常用家庭", *first],
                       ["专题", "隔夜存放", "P2同样提及抑菌", "核对储存条件", *second],
                       ["行动", "改款评审", "若常用模式需要再次启动", "评估自动续接", *second]]}

    audited, _, rejected = integrate(source, data, notes, ask)
    assert not rejected
    path = tmp_path/"sku.json"
    path.write_text(Bundle(items={audited.identity: audited}).model_dump_json())
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS", str(path))
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
    q = Obj(own="A", category_code="OTHER", peer_skus=["B", "C"], top_n=2, channel=book.channel)
    report = sku_report.document(snap, q)
    assert len(report.sections) == 8 and report == sku_report.document(snap, q)
    assert report.details["sku_report"].business.method == "sku-business-v3"
    assert "隔夜存放" in report.sections[3].body and "评估自动续接" in str(report.sections[7].table)
    assert "P2" not in str(report.sections) and not report.gaps
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", "0"*64)
    partial = sku_report.document(snap, q)
    assert partial.gaps and "隔夜存放" not in str(partial.sections)


def test_nonpromoted_reverse_evidence_blocks_new_development():
    from catforge_gtm.sku_brief import direct_pairs
    store = {
        "p": Obj(reason="H1", conditions=["定时"]),
        "o": Obj(reason="H2", conditions=["定时"], basis="原句"),
        "u": Obj(reason="H3", conditions=[], basis="原句"),
    }
    anchor = Obj(core=[Obj(level="结果", label="干燥", evidence=["p"])])
    hits = [Obj(state="具备", label="干燥", evidence=["o", "u"])]
    pairs = direct_pairs(Obj(evidence_index=store), anchor, hits, "P1", "P0")
    assert pairs == [("P1.H1", "P0.H2", "干燥")]
    claims, notes = plan()
    claims["P1.H1"][2:] = ["干燥结果受定时影响", ["定时功能开启时干燥"]]
    notes[4]["本款已具备"] = []
    assert any(r.kind == "补强" for r in compile_sample(claims, notes).rows)
    brief, _ = compile_choices("a"*64, claims, notes, "mock", {"P1": {"本款已回应": pairs}})
    assert not any(r.kind == "补强" for r in brief.rows)


def test_different_rival_peak_must_be_removed_on_both_sides():
    book = ledger(trade("B", 140, 105, weekly_units=[20]*4+[100, 10, 20, 10]))
    x = Obj(price_volume_analysis=book, competitor_roles=[role("B", 2)])
    row, = roles(x, market(book)[0])
    assert "26W05" in row.implication and "对方售出40 台，本款售出80 台" in row.implication
    missing = ledger(trade("B", 140, 105, weekly_units=[20]*4+[100, None, 20, 10]))
    x.price_volume_analysis = missing
    row, = roles(x, market(missing)[0])
    assert "26W05" not in row.implication


def test_factory_build_and_read_rejects_orphan_investment(tmp_path, monkeypatch):
    import json
    from ops import sku_plan
    from ops.sku_panel import PANEL
    from catforge_gtm.sku_brief import validate_rows
    claims, notes = plan()
    prepared = tmp_path / "inputs"
    prepared.mkdir()
    data = dict(identity="a"*64, category_code="OTHER", claims=claims, context={"P0": {"参数": []}})
    (prepared / "00.json").write_text(json.dumps(data))
    def client(cache, model):
        cache.mkdir(exist_ok=True)
        def ask(task, payload):
            assert model == "synthetic" and "category_code" not in payload
            if task == sku_plan.PLAN:
                assert payload == claims
                return notes[0]
            if task == sku_plan.ALIGN:
                return notes[1]
            if task == sku_plan.ADVICE:
                return notes[2]
            if task == sku_plan.REVIEW:
                return notes[4]
            if task == sku_plan.SCOPE:
                return {"其他商品": {}}
            from ops.sku_challenge import COMPARE, RECHECK
            assert task.startswith(PANEL) or task in (COMPARE, RECHECK)
            return {"结论": [["行动", "计划", "需要额外操作", "升级控制", "P0.H1", "P1.H1", "自动干燥", "自动干燥"]]}
        return ask
    monkeypatch.setattr(sku_plan, "client", client)
    bundle = sku_plan.compile_directory(prepared, tmp_path/"out", "synthetic", 1)
    item = Bundle.model_validate_json(bundle.read_bytes()).items["a"*64]
    assert item.method == "choice-brief-v3" and not any(r.kind == "行动" for r in item.rows)
    injected = Entry(kind="行动", title="计划", judgment="需要额外操作", action="升级控制", refs=["P0.H1", "P1.H1"])
    with pytest.raises(ValueError, match="行动缺少对应专题"):
        validate_rows([*item.rows, injected], claims)


def test_price_alternative_survives_stronger_scale_and_product_rivals():
    peers = [trade("B", 1200, 80), trade("C", 64, 101), trade("D", 25, 119)]
    group = Obj(price_volume_analysis=ledger(*peers), competitor_roles=[role(t.sku, 2 if t.sku == "D" else 1)
                                                                     for t in peers])
    rows = list(roles(group, market(group.price_volume_analysis)[0]))
    assert rows[0].sku == "B" and "规模对手" in rows[0].signals
    assert [r.sku for r in rows if "成交价最接近" in r.signals] == ["C"]
    assert [r.sku for r in rows if r.product == "核心产品对手"] == ["D"]

def test_only_one_priced_period_does_not_reorder_noncomparable_rivals():
    def positions(a, b):
        trades = [trade(k, 100, p, missing=["26W01"], previous=None, previous_price=None,
                        previous_gap=None) for k, p in (("B", a), ("C", b))]
        group = Obj(price_volume_analysis=ledger(*trades), competitor_roles=[role(t.sku, 1) for t in trades])
        observations, decision, _ = market(group.price_volume_analysis)
        assert "暂缓" in decision
        return [r.sku for r in roles(group, observations)]
    assert positions(80, 130) == positions(130, 80)


def test_supplemental_brand_requires_two_lower_prices_and_same_segment():
    from catforge_gtm.sku_evidence import context
    snap, products, book = evidence_sample()
    assert not context(snap, products, book).growing_range
    snap.category_pack.cards["F"]["segment"] = "1"
    assert not context(snap, products, book).growing_range
    for row in snap.catalog.retail["F"]:
        row.amount = row.quantity * 95
    snap.category_pack.decision_sources["C"] = [Obj(kind="claim", links=["path"], evidence_id="k",
                                                        value="一次可运行30分钟")]
    pair = context(snap, products, book).growing_range
    assert [o.trade.sku for o in pair] == ["F", "C"]
    assert pair[1].passages == (("k", "一次可运行30分钟"),)
    snap.catalog.products["F"].brand = "第二品牌"
    assert not context(snap, products, book).growing_range
