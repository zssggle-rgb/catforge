"""Only synthetic passages, decisions and offline package pins."""
import asyncio
import hashlib
from types import SimpleNamespace as Obj

import pytest

from catforge_gtm.sku_brief import (EDITORIAL, Bundle, Decision, Quote, inputs, locate_quote, materials,
                                    pinned_bundle, product_context, read_brief, validate_rows)
from ops.sku_business_batch import _check_binding, batch
from ops.sku_decisions import compile_choices
from ops.sku_editor import comparisons, integrate


@pytest.fixture
def sample():
    skus = ("A", "B", "C")
    cards = {s: dict(limits=[], reasons={"H1": dict(role="核心", text=s + "关机维护")}) for s in skus}
    passages = ["夜间低噪运行", "结束后自动干燥", "结束后自动干燥", "储存期间持续抑菌"]
    sources = {s: [Obj(evidence_id=f"{s}/E{i}", value=text, label="维护",
                       links=[Obj(reasons=["H1"], standard=s + "/R")]) for i, text in enumerate(passages)]
               for s in skus}
    pack = Obj(edition="test", cards=cards, decision_sources=sources)
    scope = Obj(project_id="p", source_id="s", instance="test", category_code="AC")
    grant = Obj(evidence=True, own={"A"}, competitors={"B", "C"})
    weeks = tuple(f"W{i}" for i in range(8))
    snap = Obj(scope=scope, category_pack=pack, catalog=Obj(grant=grant), version="test",
               weekly_edition=Obj(weeks=weeks))
    report = Obj(products=[Obj(sku=s, core=[], operations=[]) for s in skus], context=None,
                 competitor_roles=[Obj(sku=s, forward=[], reverse=[]) for s in skus[1:]],
                 price_volume_analysis=Obj(channel="电商", weeks=weeks))
    key, facts = materials(snap, report.products)
    report.evidence_index = facts
    source = dict(identity=key, claims=inputs(facts), context=product_context(report))
    plan = {"主推": "P0.H1", "深挖": "P0.H1", "补强": ["P2.H1"],
            "逐项": {"P0.H1": ["需要维护吗", "维护", ["P1.H1"], "核对运行条件", "说明维护步骤"]}}
    align = {"对照": {"P0.H1": ["P1.H1", "P2.H1"]}, "共同": [["维护", "P0.H1", ["P2.H1"]]]}
    notes = [plan, align, {}, {}, {}, {}]
    base, rejected = compile_choices(key, source["claims"], notes, "fixture", source["context"])
    assert not rejected
    query = Obj(category_code="AC", own="A", peer_skus=skus[1:], top_n=2, channel="电商", view="sku_report")
    raw = dict(version=snap.version, scope=dict(category_code="AC"), status="partial")
    return Obj(snap=snap, query=query, report=report, raw=raw, key=key, facts=facts,
               source=source, notes=notes, base=base)


def line(kind, left="持续抑菌", right="持续抑菌", peer="P1.H1"):
    return [kind, kind + "评审", kind + "判断", kind + "建议", "P0.H1", peer, left, right]


def edit(s, *lines):
    return integrate(s.base, s.source, s.notes, lambda *_: {"结论": list(lines)})


def pin(s, item, tmp_path, monkeypatch):
    raw = Bundle(items={s.key: item}).model_dump_json().encode()
    path = tmp_path / "bundle.json"
    path.write_bytes(raw)
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS", str(path))
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", hashlib.sha256(raw).hexdigest())
    return read_brief(s.key, s.facts, s.source["context"])


def test_quotations_keep_slot_and_character_offset_through_replay(sample, tmp_path, monkeypatch):
    s = sample
    q = Quote(passage_index=2, start=3, text="自动干燥")
    item, _, errors = edit(s, line("行动", q, q.model_dump()), line("专题", q, q), line("定位", q, q))
    assert not errors and pin(s, item, tmp_path, monkeypatch) == item
    assert s.facts["P0.H1"].quotes[q.passage_index] == "E2"
    assert all(r.quotes == (q, q) for r in item.rows[-3:])
    assert locate_quote(s.source["claims"]["P0.H1"][3], "持续抑菌") == Quote(
        passage_index=3, start=4, text="持续抑菌")
    assert pin(s, s.base, tmp_path, monkeypatch) == s.base


@pytest.mark.parametrize("bad", [
    "自动干燥", "改写引文", "抑菌", {"passage_index": 1, "start": 0, "text": "自动干燥"},
    {"passage_index": 4, "start": 0, "text": "持续抑菌"}, {"passage_index": True, "start": 3, "text": "自动干燥"},
])
def test_ambiguous_short_forged_or_invalid_quote_is_rejected(sample, bad):
    item, _, errors = edit(sample, line("专题", bad))
    assert errors and item.rows == sample.base.rows


@pytest.mark.parametrize("left,right", [
    ("仅在经济模式下自动清洗", "仅在强力模式下自动清洗"),
    ("内机支持自动清洗", "外机支持自动清洗"),
    ("内机不支持自动清洗", "内机支持自动清洗"),
])
def test_scope_is_checked_on_the_selected_sentence(sample, left, right):
    for key, text in (("P0.H1", left), ("P1.H1", right)):
        sample.source["claims"][key][3] = ["内机仅在经济模式下运行。" + text]
    item, _, errors = edit(sample, line("专题", "自动清洗", "自动清洗"))
    assert errors and item.rows == sample.base.rows


def test_same_reasons_and_same_text_at_different_slots_cannot_support_action(sample, tmp_path, monkeypatch):
    s = sample
    first = Quote(passage_index=1, start=3, text="自动干燥")
    second = first.model_copy(update={"passage_index": 2})
    item, _, errors = edit(s, line("定位", second), line("行动", second), line("专题", first))
    assert [i for i, _ in errors] == [0, 1] and item.rows[-1].kind == "专题"
    assert pin(s, item, tmp_path, monkeypatch) == item
    topic = item.rows[-1]
    for quotes in ((), (second, topic.quotes[1]), (topic.quotes[1], first)):
        action = topic.model_copy(update=dict(kind="行动", action="改款", judgment="如果需要", quotes=quotes))
        forged = item.model_copy(update=dict(rows=(*item.rows, action)))
        assert pin(s, forged, tmp_path, monkeypatch) is None
    for quotes in ((), (first.model_copy(update={"start": 0}), topic.quotes[1])):
        forged = item.model_copy(update=dict(rows=(*s.base.rows, topic.model_copy(update=dict(quotes=quotes)))))
        assert pin(s, forged, tmp_path, monkeypatch) is None


def test_supplemental_experience_is_never_a_second_read(sample, tmp_path, monkeypatch):
    s = sample
    extra, = [r for r in s.base.rows if r.kind == "体验" and "P2.H1" in r.refs]
    assert not extra.paired_experience and extra.title.startswith("补充观察")
    assert comparisons(s.base) == {"P0.H1": ["P1.H1"]}
    item, _, errors = edit(s, line("专题", peer="P2.H1"), line("专题"))
    assert len(errors) == 1 and "双读" in errors[0][1]
    invalid = item.rows[-1].model_copy(update=dict(refs=extra.refs))
    forged = item.model_copy(update=dict(rows=(*s.base.rows, invalid)))
    assert pin(s, forged, tmp_path, monkeypatch) is None
    with pytest.raises(ValueError, match="双读"):
        validate_rows(forged.rows, s.source["claims"])


def test_batch_requires_both_pins_and_checks_bytes_before_writing(sample, tmp_path, monkeypatch):
    s = sample
    output = tmp_path / "reports"
    pin(s, s.base, tmp_path, monkeypatch)
    monkeypatch.delenv("CATFORGE_SKU_BRIEFS_SHA256")
    with pytest.raises(ValueError, match="同时配置"):
        asyncio.run(batch(s.snap, [s.query], output, "replay"))
    monkeypatch.setenv("CATFORGE_SKU_BRIEFS_SHA256", "f" * 64)
    with pytest.raises(ValueError, match="版本不匹配"):
        asyncio.run(batch(s.snap, [s.query], output, "replay"))
    assert not output.exists()


def test_partial_replay_still_requires_the_exact_package_and_quotations(sample, tmp_path, monkeypatch):
    s = sample
    item, _, _ = edit(s, line("专题"), line("行动"))
    assert pin(s, item, tmp_path, monkeypatch) == item
    expected = pinned_bundle()
    decisions = [Decision(kind=r.kind, title=r.title, judgment=r.judgment, action=r.action,
                          subjects=["A", "B"], evidence=r.refs, quotes=r.quotes, confidence="conditional")
                 for r in reversed(item.rows) if r.kind in EDITORIAL]
    biz = Obj(identity=s.key, method="sku-business-v3", model=item.model, instructions=item.instructions,
              review=item.review, decisions=decisions, desk=None)
    s.report.business = biz

    def verify(bundle):
        _check_binding(s.snap, s.query, s.raw, s.report, bundle)

    verify(expected)
    for field in ("identity", "model", "instructions", "review", "method"):
        with monkeypatch.context() as patch, pytest.raises(ValueError):
            patch.setattr(biz, field, "changed")
            verify(expected)
    with pytest.raises(ValueError, match="未命中"):
        verify(Bundle(items={}))
    with pytest.raises(ValueError, match="已变更"):
        verify(Bundle(items={s.key: item.model_copy(update=dict(binding="0" * 64))}))
    biz.decisions[0] = decisions[0].model_copy(update=dict(quotes=()))
    with pytest.raises(ValueError, match="回放审阅引文"):
        verify(expected)
    s.report.business = Obj(identity=s.key, method="sku-business-v2", review=None, instructions=None,
                            model=None, decisions=[])
    verify(None)
    with pytest.raises(ValueError, match="静默降级"):
        verify(expected)
