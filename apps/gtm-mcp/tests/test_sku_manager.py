"""Business review tests use fictional products, without a case-specific answer key."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as Box
import subprocess

import pytest

from catforge_gtm import sku_report, sku_brief
from ops import sku_manager as cli, sku_manager_input as source
from ops.sku_manager_model import Draft, Revision, Row, Session, Thesis, codex, read, save
from ops.sku_manager_report import compose
from ops.sku_manager_review import WIDTHS, Candidate, apply_revision, assess, defects


def sample(monkeypatch, complete=True):
    weeks = [f"24W0{i}" for i in range(1, 9)]
    scope = dict(category_code="DEMO", previous=weeks[0:4:3], current=weeks[4::3], channels=["商场"])
    products = [Box(sku=k, name="甲 AX" if k == "A" else k+"款", lead=[k]) for k in ["A", "B"]]
    trades = [dict(sku=k, weekly_units=["2"]*8, weekly_prices=["30"]*8, previous_price="30",
                   previous="8", price="30", current="8", missing=[]) for k in ["A", "B"]]
    if not complete:
        trades[0].update(missing=[weeks[-1]], price=None, current=None)
        trades[0]["weekly_units"][-1] = None
    ledger = dict(weeks=weeks, channel="商场", trades=trades)
    raw = dict(subjects=[dict(sku="A", role="own", model="AX", brand="甲")], scope=scope, version="v",
               analysis_id="demo", view="sku_report", detail="full", data={"sku_report": {}})
    signals = [Box(evidence=["r"], kind="取舍", judgment="适合狭小空间")]
    extra = Box(sku="C", name="丙款", passages=[("c", "底座小")], model_dump=lambda **_: {})
    proofs = {"r": Box(sku="A", reason="H", passages=["折叠"]),
              "s": Box(sku="B", reason="H", passages=["可移动"]),
              "t": Box(sku="B", reason="H", passages=["配脚轮"])}
    study = Box(products=products, graph_version="g", board_version="b", evidence_index=proofs,
                context=Box(alternatives=[extra]), business=Box(decisions=signals, identity=1),
                competitor_roles=[Box(sku="B", primary="同用途", relation="", reasons=[])],
                price_volume_analysis=Box(model_dump=lambda **_: ledger))
    monkeypatch.setattr(source, "Study", Box(model_validate=lambda _: study))
    monkeypatch.setattr(source, "product_context", lambda _: {"P0": {"参数": [["高度", "可调"]]}})
    monkeypatch.setattr(source, "binding", lambda *_: "match")
    return raw


def proposal(case):
    def row(*cells):
        return Row(cells=cells, refs=["P0.H", "P1.H", "X1.H1"])

    thesis = Thesis(primary="P1", weekly="P1" if case.comparable else "", challenge="X1",
                    **{k: row(k) for k in list(Thesis.model_fields)[3:]})
    data = {k: [row(k, *(["内容"]*(width-1)))] for k, width in WIDTHS.items()}
    data.update(roles=[row("P1", "直接替代", "可移动", "优先移动")], rivals=[],
                others=[row("X1", "占地")], introduction=[row(str(i), "简述") for i in range(6)],
                gaps=[row("卖点说明不足", "高度", "宽度", "尺寸")])
    for name in ("reasoning", "risks", "actions", "weights"):
        data[name].append(row(*(name+str(i) for i in range(WIDTHS[name]))))
    return Candidate(thesis=thesis, draft=Draft(**data))


def approved():
    return dict(verdict="通过", strengths=[str(i) for i in range(7)], findings=[])


def workflow(c):
    first = proposal(c)
    failure = dict(approved(), verdict="退回",
                   findings=[dict(area="thesis.family", defect="人群泛化", requirement="说明收纳限制")])
    edit = dict(changes=[dict(area="thesis.family", rows=[dict(cells=["常搬动的家庭"], refs=["P0.H"])])])
    return iter([first.thesis, first.draft, failure, edit, approved(), approved()])


def test_end_to_end_cached_and_withheld(monkeypatch, tmp_path):
    case = source.build(sample(monkeypatch))
    assert not defects(case, proposal(case))
    sample_copy = proposal(case)
    sample_copy.thesis.conflict.cells = ["选购要点。差异。"]
    assert compose(case, sample_copy).chapters[0].lead == ("选购要点。", "差异。\nfamily")
    output = tmp_path / "published"
    run = iter([*workflow(case), dict(changes=[]), approved(), dict(changes=[]), dict(changes=[]), dict(changes=[]), approved()])
    backend = lambda *_: next(run)
    with pytest.raises(ValueError, match="复审"):
        cli.publish(case, tmp_path, output, limit=0, backend=backend)
    assert not output.exists()
    receipt = cli.publish(case, tmp_path, output, backend=backend)
    assert receipt["revisions"] == 1 and "常搬动" in (output / receipt["file"]).read_text()
    assert [v["passed"] for v in read(output / "reviews.json")] == [False, True, True, True, True]
    assert read(output / "reviews.json")[-1]["stage"] == "handoff"
    assert cli.publish(case, tmp_path, tmp_path / "again", backend=backend) == receipt
    path = next((tmp_path / "A").glob("draft-*.json"))
    save(path, dict(read(path), request="wrong"))
    with pytest.raises(ValueError, match="缓存"):
        assess(case, Session(path.parent, backend))


def test_terminal_review_can_reopen_passed_proposal(monkeypatch, tmp_path):
    case = source.build(sample(monkeypatch))
    for k, values in {"P0": [7, 6, 3, 2], "P1": [3, 8, 4, 2]}.items():
        case.sales[k]["weekly_units"][-4:] = values
    case.sales["P1"]["weekly_prices"][-4:] = [1, 50, 10, None]
    case.sales["P1"].update(previous=4, current=12)
    from ops.sku_manager_review import pressure
    p = pressure(case)["P1"]
    assert p["对手较贵仍领先"] == ["24W06"] and p["对手从落后到反超"]
    assert p["对手更便宜但未领先"] == ["24W05"] and p["对手同价或更便宜且领先"] == ["24W07"]
    thesis, draft, failure, edit, *_ = workflow(case)
    seq = iter([thesis, draft, approved(), failure, edit, approved()])
    item, history = assess(case, Session(tmp_path, lambda *_: next(seq)))
    assert item.thesis.family.cells == ["常搬动的家庭"]
    assert [(h["stage"], h["passed"]) for h in history] == [
        ("review", True), ("editor", False), ("editor", True)]


def test_incomplete_and_guards(monkeypatch):
    raw = sample(monkeypatch, False)
    with pytest.raises(ValueError, match="规格附件"):
        source.build(raw, supplement={"images": {}, "binding": "different"})
    case = source.build(raw)
    assert not case.comparable and "P0.H" in case.facts and case.signals["建议1"].endswith("空间")
    c = proposal(case)
    assert not defects(case, c)
    report = compose(case, c)
    assert len(report.chapters) == 7 and "成交位置" in report.chapters[5].blocks[0].heading
    c.thesis.weekly = "P1"
    c.thesis.primary = c.thesis.challenge = "P9"
    d = c.draft
    d.introduction = d.roles = d.actions = d.topic = []
    d.essential = d.value
    d.risks[0].refs = ["P1.H"]
    d.others[0].refs = ["Z"]
    d.gaps[0].cells[0] = "关键功能缺失"
    d.gaps[0].refs = ["P1.H"]
    d.price[0].cells = ["审稿", "图谱"]
    d.watch *= 4
    d.latent[0].cells = []
    assert {e.area for e in defects(case, c)} >= {"thesis.weekly", "thesis.primary", "thesis.challenge",
            "introduction", "roles", "actions", "topic", "value", "risks.0", "others.0",
            "gaps.0", "price.0", "watch", "latent.0"}


def test_revision_is_scoped(monkeypatch):
    c = proposal(source.build(sample(monkeypatch)))
    edit = dict(rows=[dict(cells=["问题", "答案"], refs=["P0.H"])])
    def change(*areas):
        return apply_revision(c, Revision(changes=[dict(area=a, **edit) for a in areas]))
    for areas in (("roles.9",), ("value", "value.0"), ("misc",), ("thesis.weekly",), ()):
        with pytest.raises(ValueError):
            change(*areas)
    addition = Revision(changes=[dict(area="reasoning.2", **edit), dict(area="reasoning.3", **edit)])
    with pytest.raises(ValueError):
        apply_revision(c, addition)
    assert len(apply_revision(c, addition, append=True).draft.reasoning) == 4
    with pytest.raises(ValueError):
        apply_revision(c, Revision(changes=[dict(area="reasoning.4", **edit)]), append=True)
    after = change("draft.topic", "reasoning.0")
    assert after.draft.topic == [after.draft.reasoning[0]] and c.draft.topic != after.draft.topic


def test_cli_paths(monkeypatch, tmp_path):
    save(tmp_path / "case.json", sample(monkeypatch))
    save(tmp_path / "other.json", [])
    index = source.catalogue(tmp_path)
    assert source.resolve(index, "ax") == source.resolve(index, "A")
    for category, channel in [("OTHER", None), (None, "网店")]:
        with pytest.raises(ValueError):
            source.resolve(index, "ax", category, channel)
    args = ["--source", str(tmp_path), "--work", str(tmp_path/"w"), "--target", str(tmp_path/"t")]
    with pytest.raises(ValueError, match="重复"):
        cli.main(args + ["A", "AX"])
    def broken(*_, **kwargs):
        raise subprocess.TimeoutExpired("model", 1)
    monkeypatch.setattr(cli, "publish", broken)
    assert cli.main(args + ["A"]) == 1
    assert read(tmp_path/"t"/"batch.json")["A"]["status"] == "withheld"


def test_sku_only_entry(monkeypatch, tmp_path):
    folder = tmp_path / "study"
    folder.mkdir()
    save(folder / "case.json", sample(monkeypatch))
    monkeypatch.setenv("CATFORGE_SKU_REPORT_HOME", str(tmp_path))
    config = tmp_path / "manager.json"
    save(config, dict(source="study", release="package"))
    with pytest.raises(ValueError, match="唯一"):
        cli.main(["AX"])
    save(config, dict(source="study", category="DEMO", channel="商场"))
    publish = cli.publish

    def automatic(case, *args, **kwargs):
        steps = iter([*workflow(case), dict(changes=[]), approved(), dict(changes=[]), dict(changes=[]), dict(changes=[]), approved()])
        return publish(case, *args, **kwargs, backend=lambda *_: next(steps))

    monkeypatch.setattr(cli, "publish", automatic)
    from ops import sku_decision
    assert cli.main(["AX"]) == sku_decision.main(["auto", "A"]) == 0
    files = list((tmp_path / "reports").glob("*/A/*.html"))
    assert len(files) == 2 and files[0].read_bytes() == files[1].read_bytes()
    assert read(files[0].with_name("evidence.json"))["facts"]["P0.H"] == "折叠"


def test_live_choice_and_channel(monkeypatch):
    def matching(sel):
        return ["AA"] if sel.lookup == "sku" else []
    monkeypatch.setattr(sku_brief, "materials", lambda *_: ("id", {}))
    monkeypatch.setattr(sku_report, "study", lambda *a: Box(products=[], channel=a[-1]))
    monkeypatch.setattr(sku_report, "_names", lambda *_: {})
    monkeypatch.setattr(sku_report, "analyze", lambda snap, group, _: Box(
        price_volume_analysis=Box(weeks=list(range(8))), model_dump=lambda **_: {"selected": group.channel}))
    rows = [Box(channel=c, week=i, amount=4, quantity=2) for i, c in enumerate("UVV")]
    snap = Box(weekly_edition=Box(weeks=list(range(8))), version="v", check_current=lambda: None,
               scope=Box(project_id="abc"), catalog=Box(matching=matching, retail={"AA": rows},
               products={"AA": Box(sku="AA", brand="A", model="AX")}))
    assert cli.current_study({"DEMO": snap}, "AA", None, None)["data"]["sku_report"]["selected"] == "V"
    with pytest.raises(ValueError):
        cli.current_study({"DEMO": snap}, "AA", "OTHER", None)


def test_extra_passages_and_final_return(monkeypatch, tmp_path):
    from ops.sku_manager_finish import complete, finish, report_for
    raw = sample(monkeypatch)
    archive = dict(identity=1, category_code="DEMO",
                   claims={"P0.H9": ["次要", [], "", ["贴墙"]], "P1.H4": ["其他", [], "", []]})
    with pytest.raises(ValueError, match="比较组"):
        source.build(raw, archive=dict(archive, identity=2))
    case = source.build(raw, archive=archive)
    assert "P0.H9-full" not in case.facts
    full = complete(case)
    assert full.facts["P0.H9-full"] == "贴墙" and full.source_hash != case.source_hash
    case.sales["X1"].update(price=15, current=9)
    c = proposal(case)
    assert "外围对照" in str(report_for(case, c).chapters[5])
    _, _, failure, fix, *_ = workflow(case)
    seq = iter([dict(changes=[dict(area="roles.85", rows=[])]), fix, failure,
                dict(changes=[dict(area="thesis.family", rows=[dict(cells=["靠墙使用"], refs=["P0.H9-full"])])]),
                approved(), dict(changes=[dict(area="thesis.priority", rows=[dict(cells=["收纳风险"], refs=["P1.H"])])]),
                approved(), dict(changes=[dict(area="thesis.family", rows=[dict(cells=["靠墙使用且经常移动"], refs=["P0.H9-full"])])]),
                approved(), dict(changes=[]), dict(changes=[]), approved()])
    history = [{"round": 0}]
    _, result, history = finish(case, c, Session(tmp_path, lambda *_: next(seq)), history, 2)
    assert result.thesis.family.cells == ["靠墙使用且经常移动"] and history[-1]["passed"]
    assert history[-2]["stage"] == "consistency" and result.thesis.priority.cells == ["收纳风险"]
    noop = dict(changes=[])
    seq = iter([noop, approved(), noop, dict(changes=[dict(area="risks.49", rows=[])]),
                fix, approved(), noop, approved()])
    _, result, h = finish(case, c, Session(tmp_path/"amend", lambda *_: next(seq)), [{"round": 0}], 1)
    assert h[-2]["stage"] == "final" and h[-1]["passed"]
    assert result.thesis.family.cells == ["常搬动的家庭"]
    follow = dict(changes=[dict(area="actions.2", rows=[dict(cells=["售后", "检查原地取用", "移位后改善"], refs=["P0.H"])])])
    seq = iter([noop, approved(), noop, noop, follow, approved()])
    _, amended, h = finish(case, c, Session(tmp_path/"follow", lambda *_: next(seq)), [{"round": 0}], 1)
    assert h[-1]["stage"] == "handoff" and amended.draft.actions[2].cells[0] == "售后"
    bad = dict(changes=[dict(area="risks.49", rows=[])])
    seq = iter([noop, approved(), noop, bad, bad])
    with pytest.raises(ValueError, match="购买取舍"):
        finish(case, c, Session(tmp_path/"invalid", lambda *_: next(seq)), [{"round": 0}], 1)
    seq = iter([dict(changes=[]), failure])
    with pytest.raises(ValueError, match="复核未通过"):
        finish(case, c, Session(tmp_path/"halt", lambda *_: next(seq)), [{"round": 0}], 0)


def test_standalone_claim_reopens_unchanged_signed_draft(monkeypatch, tmp_path):
    case = source.build(sample(monkeypatch))
    first = proposal(case)
    first.draft.value[0].cells = ["任何角落都能收纳", "折起后便于收纳", "仍要看空位大小"]
    noop = dict(changes=[])
    rejection = dict(approved(), verdict="退回", findings=[
        dict(area="value.0", defect="折叠不保证适合所有空位", requirement="只承诺折叠收纳")])
    corrected = dict(cells=["不用时可折叠", "方便收纳", "移动时还可看乙款脚轮"], refs=["P0.H", "P1.H"])
    answers = iter([first.thesis, first.draft, approved(), approved(), noop, approved(), noop, noop,
                    noop, rejection, dict(changes=[dict(area="value.0", rows=[corrected])]), approved()])
    seen = []

    def review(prompt, _):
        seen.append(prompt)
        return next(answers)

    product = tmp_path / "signed"
    receipt = cli.publish(case, tmp_path / "queue", product, backend=review)
    html = (product / receipt["file"]).read_text()
    assert "任何角落都能收纳" not in html and "不用时可折叠" in html
    assert "逐字单看" in seen[-3] and "折叠不保证" in seen[-2] and "不用时可折叠" in seen[-1]
    assert [r["passed"] for r in read(product / "reviews.json") if r["stage"] == "handoff"] == [False, True]


def test_trading_assumptions_require_new_signoff(monkeypatch, tmp_path):
    from ops.sku_manager_finish import ambiguous_premium, finish, trading_assumptions
    case = source.build(sample(monkeypatch))
    original = proposal(case)
    topic = original.draft.topic[0]
    topic.refs = ["P0.H", "P1.H"]
    topic.cells[0] = "值得为收纳多付钱吗？"
    case.sales["P1"]["price"] = "20"
    assert not ambiguous_premium(case, topic)
    case.sales["P1"]["price"] = "40"
    assert ambiguous_premium(case, topic)
    assert ambiguous_premium(source.build(sample(monkeypatch, False)), topic)
    original.draft.actions[0].cells[1] = "优先解决已确认的缺货问题"
    assert set(trading_assumptions(case, original)) == {"actions.0", "topic.0"}
    corrected = dict(changes=[
        dict(area="topic.0", rows=[dict(cells=["折叠与移动哪项更省力？", "看是否常搬动"], refs=topic.refs)]),
        dict(area="actions.0", rows=[dict(cells=["渠道", "先查库存", "有缺口才补货"], refs=["P0.T"])])])
    noop = dict(changes=[])
    prefix = [noop, approved(), noop, noop, noop, approved()]
    steps = iter(prefix + [corrected, approved()])
    _, result, history = finish(case, original, Session(tmp_path, lambda *_: next(steps)), [{"round": 0}], 1)
    assert not trading_assumptions(case, result) and history[-1]["stage"] == "scope"
    steps = iter(prefix + [noop, noop])
    with pytest.raises(ValueError, match="适用前提"):
        finish(case, original, Session(tmp_path/"unresolved", lambda *_: next(steps)), [{"round": 0}], 1)


def test_optional_business_objection_is_bound_to_original(monkeypatch, tmp_path):
    case = source.build(sample(monkeypatch))
    noop = dict(changes=[])
    edit = dict(changes=[dict(area="thesis.priority", rows=[dict(cells=["先说明折叠尺寸"], refs=["P0.H"])])])
    seq = iter([*workflow(case), noop, approved(), noop, noop, noop, approved(), edit, approved()])
    folder = tmp_path / "requests"
    backend = lambda *_: next(seq)
    draft = tmp_path / "direct"
    receipt = cli.publish(case, folder, draft, backend=backend)
    assert "feedback" not in receipt
    feedback = dict(source=receipt["source"], decision=read(draft / "report.json")["measures"]["response"],
                    issues=["收纳后需要多大地方？"])
    for bad in (dict(source="other"), dict(decision="other"), dict(issues=[])):
        with pytest.raises(ValueError):
            cli.publish(case, folder, tmp_path / "wrong", backend=backend, feedback={**feedback, **bad})
    amended = tmp_path / "amended"
    result = cli.publish(case, folder, amended, backend=backend, feedback=feedback)
    assert result["original_decision"] == feedback["decision"] and result["sha256"] != receipt["sha256"]
    assert read(amended / "reviews.json")[-1]["reader_issues"] == feedback["issues"]
    assert "先说明折叠尺寸" in (amended / result["file"]).read_text()
    assert "先说明折叠尺寸" not in (draft / receipt["file"]).read_text()


def test_repeated_objection_includes_trade_tables(monkeypatch, tmp_path):
    case = source.build(sample(monkeypatch))
    thesis, draft, failure, edit, *_ = workflow(case)
    seq = iter([thesis, draft, approved(), failure, edit, failure,
                dict(changes=[dict(area="thesis.choice", rows=[dict(cells=["清洁"], refs=["P0.H"])])]),
                failure, dict(changes=[dict(area="thesis.choice", rows=[dict(cells=["收纳"], refs=["P0.H"])])]),
                approved()])
    seen = []

    def model(text, _):
        seen.append(text)
        return next(seq)

    item, history = assess(case, Session(tmp_path, model))
    assert item.thesis.choice.cells == ["收纳"] and history[-1]["stage"] == "confirm"
    assert "以往退回要点" in seen[-1] and "量价成品" in seen[-1]


def test_same_sku_concurrency_shares_only_identical_requests(tmp_path):
    from ops.sku_manager_model import Review
    requests = []

    def backend(text, _):
        requests.append(text)
        return approved()

    def run(key):
        return Session(tmp_path, backend).ask("review", Review, "test", {"case": key})

    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(run, ["a", "a", "b"]))
    assert len(requests) == 2 and all(r.verdict == "通过" for r in results)


def test_isolated_inference(monkeypatch, tmp_path):
    def fake(args, **kw):
        assert "--ephemeral" in args and "--no-subagents" in args and "read-only" in args
        save(kw["cwd"] / "response.json", approved())
        return Box(returncode=0)
    monkeypatch.setattr(subprocess, "run", fake)
    assert codex("test", {}) == approved()
    monkeypatch.setattr(subprocess, "run", lambda *_, **kwargs: Box(returncode=2))
    with pytest.raises(RuntimeError):
        Session(tmp_path, codex).ask("step", Thesis, "test", {})
