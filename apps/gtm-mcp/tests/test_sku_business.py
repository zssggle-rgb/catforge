"""Synthetic products only. The factory provider is never contacted in tests."""
import asyncio
import hashlib
import json
import os

import pytest

from catforge_gtm.public_contract import Competition
from catforge_gtm.sku_brief import Brief, Bundle, Entry, inputs, materials, read_brief, validate_entry
from catforge_gtm.sku_competition import study
from catforge_gtm.sku_market import market, observe
from ops.sku_decisions import compile_choices
from ops.sku_plan import outside, suggest, review
from ops.sku_business_batch import generate, prepare, replay_one
from test_category_pack import CODE
import test_sku_competition

bound = test_sku_competition.bound


def query():
    return Competition(category_code=CODE, own="A", channel="电商", view="sku_report", detail="full")


def make_pack(bound, tmp_path, monkeypatch):
    key, facts = materials(bound, study(bound, "A", ["X"], "电商").products)
    left = next(k for k in facts if k.startswith("P0."))
    right = next(k for k in facts if k.startswith("P1."))
    rows = [Entry(kind=k, title="安装适配", judgment="P0和P1都讲齐平。", action="在相同柜体下核对进深。",
                  refs=[left, right]) for k in ("对手", "风险", "需求", "体验", "主推", "组合")]
    b = Brief(identity=key, model="fixture", instructions="1"*64, review="2"*64, rows=rows)
    file = tmp_path / "verified.json"
    file.write_text(Bundle(items={key: b}).model_dump_json())
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS", str(file))
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", hashlib.sha256(file.read_bytes()).hexdigest())
    return key, facts, file


def test_graph_pinned_qualitative_report(bound, tmp_path, monkeypatch):
    key, facts, file = make_pack(bound, tmp_path, monkeypatch)
    q = query()
    assert prepare(bound, q) == {"identity": key, "category_code": CODE, "claims": inputs(facts)}
    text, raw = asyncio.run(replay_one(bound, q))
    b = raw["data"]["sku_report"]["business"]
    assert b["assessment"]["风险"] == "有依据"
    assert b["assessment"]["门槛"] == "缺依据" and raw["status"] == "ok"
    assert all(set(d["subjects"]) == {"A", "X"} for d in b["decisions"])
    assert not any(s in text for s in ("分母", "P0", "P1", "去重份数", "覆盖率", "fixture", "H1"))
    assert read_brief("0"*64, facts) is None
    assert read_brief(key, {}) is None
    file.write_text(file.read_text() + " ")
    assert read_brief(key, facts) is None
    _, second = asyncio.run(replay_one(bound, q))
    assert second["status"] == "partial" and second["analysis_id"] != raw["analysis_id"]


def test_partial_transaction_does_not_erase_comparison(bound, tmp_path, monkeypatch):
    make_pack(bound, tmp_path, monkeypatch)
    bound.catalog.retail.pop("X")
    _, raw = asyncio.run(replay_one(bound, query()))
    b = raw["data"]["sku_report"]["business"]
    assert b["assessment"]["风险"] == "有依据" and b["assessment"]["量价"] == "缺依据"
    assert "暂缓" in b["price_action"] and raw["status"] == "partial"


def test_one_step_factory_uses_the_requested_scope(bound, tmp_path, monkeypatch):
    key, _, file = make_pack(bound, tmp_path, monkeypatch)
    def fake(source, target, model, jobs):
        assert model == "mock" and json.loads((source / "00.json").read_bytes())["identity"] == key
        return file
    monkeypatch.setattr("ops.sku_plan.compile_directory", fake)
    monkeypatch.delenv("CATFORGE_SKU_BRIEFS")
    asyncio.run(generate(bound, [query()], tmp_path / "batch", "mock", 1))
    assert "CATFORGE_SKU_BRIEFS" not in os.environ
    assert "安装适配" in (tmp_path / "batch/reports/00.md").read_text()


def test_product_scope_is_independent_of_other_products_and_requires_verbatim_evidence():
    observed = []
    def classify(task, facts):
        observed.append(facts)
        return {"其他商品":{"H1":"另一台机器的配件", "H2":"编造", "H3":"不存在"}}
    claims = {"P1.H1":["其他", ["附件"], "配套", ["另一台机器的配件"]],
              "P1.H2":["其他", ["安装"], "本体安装", ["齐平安装"]]}
    first = outside({"category_code":CODE, "claims":claims}, classify)
    other = {"P2.H1":claims["P1.H2"], **{k.replace("P1","P0"):v for k,v in claims.items()}}
    second = outside({"category_code":CODE, "claims":other}, classify)
    assert observed[0] == observed[-1]
    assert list(first) == ["P1.H1"] and list(second) == ["P0.H1"]


@pytest.mark.parametrize("kind,refs,word", [
    ("主推", ["P1.H1"], "其他款"),
    ("守住", ["P0.H1"], "争取覆盖"),
    ("门槛", ["P0.H1", "P1.H1"], "大家都有"),
    ("风险", ["P0.H1", "P1.H1"], "P2"),
    ("体验", ["P0.H1", "P1.H2"], "其他"),
    ("风险", ["P0.H1", "P1.H1"], "我品没有"),
])
def test_evidence_firewall(kind, refs, word):
    with pytest.raises(ValueError):
        validate_entry(Entry(kind=kind, title="核对", judgment=word, action="核对", refs=refs),
                       {"P0.H1": ["仅比较"], "P1.H1": ["核心"]})


def test_semantic_planning_on_unrelated_product():
    claims = {"P0.H7": ["核心", ["自动关屏"], "离开后自动关屏", ["摘录"]],
              "P0.H5": ["核心", ["一键启动"], "按键开机", ["摘录"]],
              "P0.H3": ["仅比较", ["语音唤醒"], "语音开机", ["摘录"]],
              "P1.H8": ["其他", ["定时关屏"], "定时关闭显示", ["摘录"]],
              "P2.H9": ["核心", ["控制开关"], "手动开关机", ["摘录"]]}
    plan = {"主推":"P0.H3", "守住":"P0.H7", "深挖":"P0.H5", "补强":["P1.H8", "P2.H9"],
            "逐项": {"P0.H7":["离开后要管吗？", "关屏", ["P1.H8", "P9.H7"], "核对离开后的状态", "演示"],
                     "P0.H5":["怎么开机？", "开机", ["P2.H9"], "看按键", "对比步骤"]}}
    align = {"对照":{"P0.H7":["P1.H8"], "P0.H5":["P2.H9"]}, "共同":[], "新意":[]}
    advice = {"组合":[["P0.H7","P0.H5","演示离开再开机"]], "借鉴":{"P1.H8":"核对定时条件"}}
    review_result = {"排除":["P1.H8"], "首选":"P0.H3", "组合":[0]}
    answers = iter([plan, align, advice, review_result])
    source = {"claims":claims}
    def ask(task, data):
        assert "摘录" not in str(data)
        return next(answers)
    first = suggest(source, ask)
    second = {"主推":"P0.H3", "补强":[]}
    notes = [*first, second, review(source, first, [second], ask), {}]
    brief, rejected = compile_choices("a"*64, claims, notes, "fake")
    assert not rejected
    assert next(x.title for x in brief.rows if x.kind == "主推") == "自动关屏"
    assert not any(x.kind == "补强" for x in brief.rows)
    assert not any("P9" in str(x) or "语音" in str(x) for x in brief.rows)
    assert [x.kind for x in brief.rows].count("对手") == 2
    assert not any(x.kind == "组合" for x in brief.rows)  # Separate links cannot establish synergy.
    claims["P0.H7"][3].append("第二条摘录")
    plan["逐项"]["P0.H7"][3] = "模拟泄漏"
    again, _ = compile_choices("a"*64, claims, notes, "fake")
    assert "模拟泄漏" not in again.model_dump_json()
    assert any("检测记录" in row.action and "自动关屏" in row.action for row in again.rows)
    assert [x.refs for x in again.rows if x.kind == "组合"] == [("P0.H7", "P1.H8")]


@pytest.mark.parametrize("gap,previous_gap,price_change,current,expected", [
    (10, -1, -3, 10, "价格防御"), (-1, -1, 3, 60, "增长跟踪"),
    (-1, -1, 3, 36, "高价对照"), (0, -1, 0, 40, "同价竞争"),
    (3, 2, 1, 16, "低价观察"), (-2, -2, 0, 16, "产品对照"),
])
def test_change_one_market_input_changes_decision(bound, gap, previous_gap, price_change, current, expected):
    book = study(bound, "A", ["X"], "电商").price_volume_analysis
    own, other = book.trades
    own = own.model_copy(update={"previous": 45})
    peer = other.model_copy(update=dict(previous=50, current=current, price_change=price_change,
                                        gap=gap, previous_gap=previous_gap, pressure="no_sustained_signal"))
    assert observe(own, peer, (peer,)).role == expected
    assert market(book)[0][0].role == "连续竞争压力"


def test_v3_mcp_client_and_factory_agree_on_review_and_version(bound, tmp_path, monkeypatch):
    from catforge_gtm.public_api import public_application
    from catforge_gtm.public_legacy import IMPACT
    from ops.sku_editor import integrate
    from test_public_api import ask, session

    q = query()
    key, _, path = make_pack(bound, tmp_path, monkeypatch)
    base = Bundle.model_validate_json(path.read_bytes()).items[key]
    prepared = prepare(bound, q, enriched=True)
    a, b = base.rows[0].refs

    def editor(_, data):
        pair = [a, b, "柜门齐平", "柜门齐平"]
        return {"结论": [["定位", "装修", "P1也承诺柜门齐平", "展示柜体净深", *pair],
                       ["专题", "安装后能否齐平", "双方均有平嵌承诺", "列出安装条件", *pair],
                       ["行动", "产品评审", "若旧柜限制开门", "评估铰链行程", *pair]]}

    updated, _, rejected = integrate(base, prepared, [{}], editor)
    assert not rejected

    def bind(item):
        path.write_text(Bundle(items={key: item}).model_dump_json())
        monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())

    async def run():
        bind(updated)
        _, offline = await replay_one(bound, q)
        app = public_application({CODE: bound}, "fixture")
        async with app.router.lifespan_context(app):
            async with session(app, "1.3") as (client, _, _):
                params = dict(own="A", view="sku_report", channel="电商", category_code=CODE)
                brief = await ask(client, IMPACT, **params)
                full = await ask(client, IMPACT, **params, analysis_id=brief["analysis_id"],
                                 version=brief["version"], detail="full")
                assert full["data"]["sku_report"] == offline["data"]["sku_report"]
                assert full["data"]["sku_report"]["business"]["method"] == "sku-business-v3"
                assert full["report"]["sections"] == offline["report"]["sections"]
                bind(updated.model_copy(update={"binding": "0"*64}))
                partial = await ask(client, IMPACT, **params, detail="full")
                assert partial["status"] == "partial" and partial["analysis_id"] != full["analysis_id"]
                assert partial["data"]["sku_report"]["business"]["review"] is None

    asyncio.run(run())
