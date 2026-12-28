from types import SimpleNamespace as Obj

import pytest

from catforge_gtm.catalog import canonical_hash
from catforge_gtm.sku_brief import UNSAFE_DEMO
from catforge_gtm.sku_desk import OPENING, Desk, binding, validate_desk
from ops.sku_challenge import adjudicate, challenges
from ops.sku_decisions import compile_choices
from ops.sku_panel import assess


def setup():
    claims = {f"P{n}.H{i}": ["核心", [name], name, [name+"的适用条件"]]
              for i, name in enumerate(("自动干燥", "储藏保温"), 1) for n in range(3)}
    pairs = {f"P0.H{n}": [f"P1.H{n}", f"P2.H{n}"] for n in (1, 2)}
    plan = {"主推": "P0.H1", "守住": "P0.H2", "逐项": {
        k: ["何时有效？", "存放", v, "检查适用条件", "关注开关状态"] for k, v in pairs.items()}}
    notes = [plan, {"对照": pairs}, {}, {}, {}, {}]
    return claims, notes


def test_adjudication_requires_both_reads_and_valid_coordinates():
    claims, notes = setup()
    notes[4] = {"不同对象": {"P0.H1": ["P1.H1", "P2.H1", "P1.H2"]}}
    answer = {"可比": [["D1", "L1", "R1"], ["D2", "L1", "R9"], ["D3", "L1", "R1"]]}
    corrected = adjudicate(claims, notes, lambda *_: answer)
    assert corrected[4]["不同对象"]["P0.H1"] == ["P2.H1", "P1.H2"]
    assert len(notes[4]["不同对象"]["P0.H1"]) == 3
    assert adjudicate(claims, corrected, None) is corrected


def test_panel_repair_reuses_primary_pair_and_rejects_wrong_sku():
    claims, notes = setup()
    brief, _ = compile_choices("a"*64, claims, notes, "test")
    source = dict(claims=claims, context={})
    def ask(_, data):
        if "组合选项" in data:
            return {"专题": [{"选择": "T3", "本款原句": "L2"}]}
        return {"专题": [dict(选择="T1", 本款原句="L1", 竞品原句="R1", 标题="何时干燥", 判断="对手关机后干燥",
                           现款="先看干燥时长", 条件="若仍需人工介入", 改款="再评估自动关机", 定位="夜间需要干燥",
                           首屏="突出运行结束后的干燥")]}
    fixed, _, errors = assess(brief, source, notes, ask)
    assert errors and {r.kind for r in fixed.rows} >= {"专题", "定位", "行动"}
    answer = dict(序号="D1", 本款="L1", 对手="R1", 场景="同时存放", 判断="对手也能干燥", 决策="核对持续时间")
    reviewed, _, skipped = challenges(fixed, source, notes, lambda *_: {
        "反例": [answer, dict(answer, 序号="D90"), dict(answer, 本款="L5"), answer]})
    assert len(skipped) == 3
    assert reviewed.rows[-1].refs == ("P0.H1", "P1.H1")
    assert reviewed.rows[-1].kind == "取舍"


def test_review_binds_prices_scope_order_and_references():
    claims, _ = setup()
    group = Obj(graph_version="g", board_version="b", context=None,
                products=[Obj(sku=c, name=c) for c in "ABC"],
                price_volume_analysis={"trades": [{"sku": c, "price": "30"} for c in "ABC"]})
    make = lambda title: (title, "两款都有干燥", "确认适用条件", ("P0.H1", "P1.H1", "P2.H1"))
    chapters = {str(i): [make("存放要求")] for i in range(1, 9)}
    chapters["0"] = [make(t) for t in OPENING]
    key = "b"*64
    review = Desk(binding=binding(group, key), model="synthetic", instructions="f"*64,
                  claims=canonical_hash(claims), chapters=chapters)
    verify = lambda r: validate_desk(r, group, key, claims, UNSAFE_DEMO, prepared=True)
    group.products[1:] = reversed(group.products[1:])
    group.price_volume_analysis["trades"].reverse()
    assert verify(review)["P1"] == "B"
    for action, refs in (("核对开关", ["P4.H1"]), ("遮挡风口", ["P1.H1"]), ("核对开关", ["P0.H1"])):
        invalid = {**chapters, "6": [["干燥", "条件", action, refs]]}
        with pytest.raises(ValueError):
            verify(Desk(**{**review.model_dump(), "chapters": invalid}))
    with pytest.raises(ValueError, match="原句"):
        verify(review.model_copy(update={"claims": "0"*64}))
    group.price_volume_analysis["trades"][0]["price"] = "29"
    with pytest.raises(ValueError, match="成交"):
        verify(review)


def test_chapter_summaries_are_independent_and_reference_their_own_rows():
    from catforge_gtm.public_report import Document
    from catforge_gtm.sku_desk import ChapterSummary, apply_desk
    from ops.export_sku_html import render

    claims, _ = setup()
    group = Obj(graph_version="g", board_version="b", context=None,
                products=[Obj(sku=c, name=c) for c in "ABC"],
                price_volume_analysis={"trades": [{"sku": c} for c in "ABC"]},
                model_copy=lambda **kwargs: None)
    def make(title):
        return (title, "两款都有干燥", "确认适用条件", ("P0.H1", "P1.H1", "P2.H1"))
    chapters = {str(i): [make(f"首项{i}"), make(f"次项{i}")] for i in range(1, 9)}
    chapters["0"] = [make(t) for t in OPENING]
    key = "b"*64
    summaries = {str(i): ChapterSummary(text=f"第{i}组干燥条件不同", rows=[1, 2]) for i in range(1, 9)}
    review = Desk(binding=binding(group, key), model="synthetic", instructions="f"*64,
                  claims=canonical_hash(claims), chapters=chapters, summaries=summaries)
    keys = validate_desk(review, group, key, claims, UNSAFE_DEMO, prepared=True)
    doc = Document("标题", "摘要", None)
    for i in range(8):
        doc.section(str(i), "原文", ("G",))
    apply_desk(doc, group, review, keys)
    for i, section in enumerate(doc.sections, 1):
        assert section.body == summaries[str(i)].text
        assert section.table.rows == tuple(r[:3] for r in chapters[str(i)])
    raw = dict(report=dict(title=doc.title, findings=[], sections=[s.model_dump(mode="json") for s in doc.sections]),
               scope=dict(current=[], previous=[]), summary=doc.summary, view="sku_report")
    html = render(raw)
    for i in range(1, 9):
        assert html.count(f"首项{i}") == html.count(f"次项{i}") == 1
        assert html.index(summaries[str(i)].text) < html.index(f"首项{i}") < html.index(f"次项{i}")
    for bad in (dict(rows=[1]), dict(rows=[1, 1]), dict(rows=[1, 3]), dict(text="两款都有干燥"),
                dict(text="首项1　两款都有干燥。确认适用条件"), dict(text="遮挡风口"), dict(text=summaries["2"].text)):
        modified = {**summaries, "1": summaries["1"].model_copy(update=bad)}
        with pytest.raises(ValueError):
            validate_desk(review.model_copy(update={"summaries": modified}), group, key, claims,
                          UNSAFE_DEMO, prepared=True)
    with pytest.raises(ValueError):
        validate_desk(review.model_copy(update={"summaries": {"1": summaries["1"]}}),
                      group, key, claims, UNSAFE_DEMO, prepared=True)


def test_legacy_table_recovers_first_row_and_keeps_appended_comparisons():
    from catforge_gtm.public_contract import Section
    from ops.export_sku_html import section_content
    group = [["对手甲", "相同", "条件一", []], ["对手乙", "不同", "条件二", []]]
    grid = dict(columns=["名称", "差距", "条件"], rows=[group[1][:3], ["补充", "差距", "条件"]])
    item = dict(body="对手甲　相同。条件一", table=grid)
    html = section_content(item, group, 1)
    assert html.index("对手甲") < html.index("对手乙") < html.index("补充")
    assert "lead" not in html and len(grid["rows"]) == 2
    assert "lead" in section_content(dict(item, body="独立小结"), group, 1)
    assert "lead" in section_content(item, list(reversed(group)), 1)
    single = section_content(dict(item, table=None), group[:1], 1)
    assert single.count("对手甲") == 1 and "<table>" in single and "lead" not in single
    section = Section(title="对比", body="", table=grid, evidence_refs=["G"])
    assert "lead" not in section_content(section.model_dump(mode="json"), None, 1)
    for empty in (None, dict(columns=["空"], rows=[]), dict(columns=["空"], rows=[[" "]])):
        with pytest.raises(ValueError):
            Section(title="对比", body="", table=empty, evidence_refs=["G"])


def test_export_retains_findings_and_escapes_html():
    from ops.export_sku_html import render
    section = dict(title="决策", body="<script>", table={"columns": ["单项"], "rows": [["甲&乙"]]})
    report = dict(title="竞品分析", findings=[dict(title="定位", text="改善使用体验")], sections=[section]*8)
    raw = dict(report=report, scope=dict(current=["26W47", "26W50"], previous=["26W43", "26W46"]),
               summary="核心判断", view="sku_report", gaps=["缺报"])
    html = render(raw)
    assert "缺报" in html and "改善使用体验" in html and "2026 年第 47 周" in html
    assert "<script>" not in html and html.count("甲&amp;乙") == 8
    report["sections"].pop()
    with pytest.raises(ValueError):
        render(raw)


def test_export_keeps_named_products_and_formats_business_statements():
    from ops.export_sku_html import paragraphs, report_filename, table
    raw = {"subjects": [{"brand": "甲", "model": "ZZ", "role": "peer"},
                        {"brand": "乙", "model": "AB/CD+1", "role": "own"}]}
    assert report_filename(raw, "设备") == "乙设备-AB／CD+1-竞品分析报告.html"
    assert report_filename(raw) == "乙-AB／CD+1-竞品分析报告.html"
    with pytest.raises(ValueError):
        report_filename({"subjects": raw["subjects"][:1]})
    text = "价格更低。甲便宜9.5元。乙支持“自动模式”。先查A&B。"
    block = paragraphs(text, headline=True)
    assert block.startswith("<p><strong>价格更低。</strong></p>")
    assert block.count("<p>") == 4 and block.endswith("<p>先查A&amp;B。</p>")
    assert "<p>甲便宜9.5元。</p>" in block
    html = table({"columns": ["问题", "差别"], "rows": [["一次能用多久？", text]]})
    assert html.count("<p>") == 4 and "一次能用多久？</td>" in html
    assert "<strong>" not in html


def test_configuration_conflict_disables_only_dependent_arguments():
    from ops.sku_plan import quarantine
    from catforge_gtm.sku_scope_guard import conflict_scope
    claims, notes = setup()
    brief, _ = compile_choices("a"*64, claims, notes, "test")
    settings = {"P0": {"参数": [["是否自动干燥", "无", "单机"]]}}
    source = {"claims": claims, "context": settings}
    disputed, _ = conflict_scope(claims, settings)
    assert disputed == {"P0.H1"}
    clean = quarantine(brief, source)
    assert clean.rows[-1].kind == "范围"
    assert all("P0.H1" not in r.refs for r in clean.rows[:-1])
    assert any("P0.H2" in r.refs for r in clean.rows)
    settings["P0"]["参数"][0][1] = "有"
    assert quarantine(brief, source) is brief


def test_comparison_does_not_transfer_another_rivals_capability():
    from catforge_gtm.sku_scope_guard import scoped_copy
    from catforge_gtm.sku_brief import Entry
    row = Entry(kind="组合", title="清洁", judgment="P1未说明自然风干", action="核对模式",
                refs=("P0.H1", "P0.H2", "P1.H1", "P1.H2"))
    facts = {k: Obj(features=["独立清洗"], statement="自动清洗") for k in row.refs}
    assert "自然风干" not in scoped_copy(row, facts).judgment
    topic = row.model_copy(update=dict(kind="专题", refs=("P0.H1", "P1.H1")))
    assert "未说明" not in scoped_copy(topic, facts).judgment
    guess = topic.model_copy(update=dict(judgment="两项功能可以一起用"))
    assert "一起用" not in scoped_copy(guess, facts).judgment


def test_comparison_only_prompts_do_not_become_promotional_evidence():
    claims, notes = setup()
    for key in ("P0.H1", "P0.H2"):
        claims[key][0] = "仅比较"
    notes[4]["不同对象"] = {"P0.H1": ["P1.H1", "P2.H1"]}
    brief, _ = compile_choices("c"*64, claims, notes, "test", {})
    assert [r.refs[0] for r in brief.rows if r.kind == "条件核对"] == ["P0.H2"]
    assert not any(r.kind in {"主推", "组合", "定位", "门槛"} for r in brief.rows)


@pytest.mark.parametrize("claim", ["重载时本款更稳，轻载时P1更快。", "P1处理得快。", "先核对容量。用久后本款更省电。"])
def test_separate_manufacturer_claims_do_not_prove_performance_ranking(claim):
    from catforge_gtm.sku_scope_guard import scoped_copy
    from catforge_gtm.sku_brief import Entry
    pair = Entry(kind="取舍", title="连续运行", judgment=claim, action="在同一负载下记录耗时",
                 refs=("P0.H1", "P1.H2"))
    facts = {"P0.H1": Obj(statement="大负载运行"), "P1.H2": Obj(statement="定时运行")}
    safe = scoped_copy(pair, facts)
    assert safe.judgment == "本款提出大负载运行。P1提出定时运行。"
    assert safe.refs == pair.refs and safe.action == pair.action
    question = pair.model_copy(update={"judgment": "同样的负载下本款能否更快完成？"})
    assert scoped_copy(question, facts) == question
    parameter = pair.model_copy(update={"judgment": "本款标称容量更大。"})
    assert scoped_copy(parameter, facts) == parameter


def test_stronger_graph_label_and_summary_cannot_expand_a_passage():
    from catforge_gtm.sku_scope_guard import grounded_copy, supported_text
    from catforge_gtm.sku_brief import Entry
    proof = Obj(statement="两年内全部免费包换", features=["全自动换新"],
                passages=["仅限原装部件", "申请换新需提交凭证"])
    other = Obj(statement="申请后免费包换", features=["一键换新"], passages=["申请后免费包换"])
    item = Entry(kind="需求", title="全自动换新", judgment="P1强调两年内全部免费包换。",
                 refs=("P0.H1", "P1.H2"), action="查阅售后条款")
    fixed = grounded_copy(item, {"P0.H1": other, "P1.H2": proof})
    assert fixed.title == "仅限原装部件。申请换新需提交凭证"
    assert fixed.judgment == "P1强调仅限原装部件。申请换新需提交凭证。"
    assert supported_text(other, other.statement) == other.statement
    assert fixed.refs == item.refs and fixed.action == item.action
    other.features = proof.features
    assert "仅限原装" not in grounded_copy(item, {"P0.H1": other, "P1.H2": proof}).title


def test_image_review_requires_same_file_product_and_binding(tmp_path):
    import hashlib
    import json
    from catforge_gtm.sku_desk import ImageEvidence
    from ops.sku_desk import image_materials
    claims, _ = setup()
    group = Obj(graph_version="g", board_version="b", context=None,
                products=[Obj(sku=c, name=c) for c in "ABC"],
                price_volume_analysis={"trades": [{"sku": c} for c in "ABC"]})
    image = tmp_path / "23.jpg"
    image.write_bytes(b"fixture")
    item = ImageEvidence(sku="B", name="B", mpc_id=4, image_id=23, period="2026-10",
                         sha256=hashlib.sha256(image.read_bytes()).hexdigest(), observation="额定容量",
                         limit="仅本期图片")
    raw = {"P1.I23": item.model_dump()}
    (tmp_path / "one.json").write_text(json.dumps(raw))
    assert image_materials(tmp_path, "one") == raw
    assert image_materials(tmp_path, "other") == {}
    image.write_bytes(b"new")
    with pytest.raises(ValueError, match="原图摘要"):
        image_materials(tmp_path, "one")
    def line(title):
        return (title, "同一配置", "核实容量", ("P0.H1", "P1.H1", "P1.I23", "P2.H2"))
    chapters = {str(i): [line("容量")] for i in range(1, 9)}
    chapters["0"] = [line(s) for s in OPENING]
    key = "b"*64
    def create(images):
        return Desk(binding=binding(group, key, images), model="synthetic", instructions="c"*64,
                    claims=canonical_hash(claims), chapters=chapters, images=images)
    def check(desk):
        return validate_desk(desk, group, key, claims, UNSAFE_DEMO, prepared=True)
    current = create({"P1.I23": item})
    assert check(current)["P1.I23"] == item.sha256
    with pytest.raises(ValueError, match="补充图片"):
        check(create({"P1.I23": item.model_copy(update={"sku": "C"})}))
    with pytest.raises(ValueError, match="已变化"):
        check(current.model_copy(update={"images": {}}))
    chapters["6"] = [("容量", "同规格", "检查", ["P0.H1", "P1.I23"])]
    with pytest.raises(ValueError, match="组合缺少"):
        check(create({"P1.I23": item}))


def test_review_can_only_link_external_images_to_selected_outside_offers():
    from catforge_gtm.sku_desk import ImageEvidence
    from catforge_gtm.sku_evidence import Context, Alternative
    claims, _ = setup()
    offer = Alternative(sku="F", name="F", previous=9, current=10, price=100, weekly=(2, 2, 3, 3),
                        shared_topics=(), reasons=("相近预算",), evidence="receipt")
    group = Obj(graph_version="g", board_version="b", context=Context(specifications={}, contrasts=(),
                alternatives=(offer,)), products=[Obj(sku=c, name=c) for c in "ABC"],
                price_volume_analysis={"trades": [{"sku": c} for c in "ABC"]})
    photo = ImageEvidence(sku="F", name="F", mpc_id=3, image_id=54, period="2026-11", sha256="d"*64,
                          observation="外形高度", limit="不含开门距离")
    def line(title):
        return (title, "交付尺寸", "核对货号", ("P0.H1", "P1.H1", "P2.H1", "X1.I54"))
    chapters = {str(i): [line("安装")] for i in range(1, 9)}
    chapters["0"] = [line(t) for t in OPENING]
    key = "a"*64
    def verify(images):
        item = Desk(binding=binding(group, key, images), instructions="c"*64, model="unit-test",
                    claims=canonical_hash(claims), images=images, chapters=chapters)
        return validate_desk(item, group, key, claims, UNSAFE_DEMO, prepared=True)
    assert verify({"X1.I54": photo})["X1.I54"] == photo.sha256
    with pytest.raises(ValueError, match="补充图片"):
        verify({"X2.I54": photo})
