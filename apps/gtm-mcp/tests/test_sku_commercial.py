"""CR-06 commercial counterexamples with synthetic, single-channel weekly facts."""
from decimal import Decimal as D
from types import SimpleNamespace as Obj

import pytest

from catforge_gtm.catalog import Catalog, Grant, Product, Weekly
from catforge_gtm.competition_metrics import ledger
from catforge_gtm.sku_evidence import adjacent, complete_rows
from catforge_gtm.sku_market import market
from catforge_gtm.sku_trading import roles, standing


WEEKS = tuple(f"26W{i:02}" for i in range(1, 9))
CHANNEL = "网店"


def weekly(sku, before, now, price=100, prior_price=100):
    recent = [now] * 4 if isinstance(now, int) else now
    prices = [price] * 4 if isinstance(price, int) else price
    return [Weekly(sku=sku, week=w, channel=CHANNEL, quantity=q, amount=q * p,
                   source="fixture", evidence_id=f"{sku}-{w}")
            for w, q, p in zip(WEEKS, [before] * 4 + recent, [prior_price] * 4 + prices, strict=True)]


def snapshot(**data):
    grant = Grant(evidence=True, own={"A"}, competitors=data.keys() - {"A", "U"})
    products = {s: Product(sku=s, model=s, brand="厂商", node="sku:" + s) for s in data}
    cards = {s: dict(market="同档", segment="S", fields={"K": {"level": "lead"}}, limits=[])
             for s in data}
    pack = Obj(cards=cards, edition="synthetic", topics={"K": "防护"}, decision_sources={})
    return Obj(category_pack=pack, weekly_edition=Obj(weeks=WEEKS),
               catalog=Catalog(grant, products, retail=data))


def ranked(book, core="X", decisions=()):
    links = [Obj(sku=t.sku, forward=[1, 2], reverse=[1, 2], direct=2 if t.sku == core else 1,
                 reverse_direct=2 if t.sku == core else 1, shared=[], distinct=[], reasons=[])
             for t in book.trades[1:]]
    study = Obj(price_volume_analysis=book, competitor_roles=links)
    return list(roles(study, market(book)[0], decisions))


@pytest.mark.parametrize("end,window", [([25, 25, 20, 18], "末周"), ([25, 25, 20, 21], "近三周"),
                                        ([25, 25, 20, 26], "近四周")])
def test_relative_watch_is_not_growth_when_both_periods_fall(end, window):
    snap = snapshot(A=weekly("A", 25, [26, 25, 15, 10]),
                    X=weekly("X", 35, end, [112, 108, 104, 100]), Y=weekly("Y", 15, 20, 120))
    book = ledger(snap, "AXY", CHANNEL)
    assert book.trades[1].pressure == "watch"
    obs, decision, _ = market(book)
    signal = next(o for o in obs if o.sku == "X")
    assert signal.role == "双方回落" and window in signal.finding
    assert "连续承压" not in decision
    first, second = ranked(book)
    assert first.sku == "Y" and second.product == "核心产品对手"
    assert second.commercial == "短期波动" and "规模对手" in second.signals
    assert [first, second] == ranked(ledger(snap, "AYX", CHANNEL))


def test_near_growing_rival_separate_from_scale_and_small_product_substitute():
    snap = snapshot(A=weekly("A", 10, 12), X=weekly("X", 1, 1, 130),
                    Y=weekly("Y", 15, 20, 102, 120), Z=weekly("Z", 50, 40, 130))
    book = ledger(snap, "AXYZ", CHANNEL)
    first, scale, small = ranked(book)
    assert first.sku == "Y" and "增长跟踪" in first.signals
    assert "上期均价高20.00 元，本期高2.00 元" in first.comparison
    assert "上期领先20 台，本期领先32 台" in first.comparison
    assert scale.sku == "Z" and scale.commercial == "规模对手"
    assert small.sku == "X" and small.product == "核心产品对手"
    assert ranked(ledger(snap, "AZYX", CHANNEL)) == [first, scale, small]


def test_growth_before_overtaking_versus_minor_growth_or_single_week_spike():
    snap = snapshot(A=weekly("A", 25, [25, 22, 24, 19]), X=weekly("X", 10, [15, 15, 15, 18], 115),
                    Y=weekly("Y", 1, [1, 1, 1, 2], 110), Z=weekly("Z", 10, [2, 120, 3, 2], 101))
    book = ledger(snap, "AXYZ", CHANNEL)
    obs, decision, _ = market(book)
    assert "守住现价" in decision
    assert obs[0].sku == "X" and obs[0].role == "增长跟踪" and "缩小" in obs[0].finding
    assert all(o.priority > 2 for o in obs[1:])
    assert obs[-1].role == "集中周观察"
    rows = ranked(book)
    assert rows[-1].sku == "Z" and rows[-1].commercial == "短期波动"
    assert "双方同时剔除26W06，对方售出7 台，本款售出68 台，本款反而领先61 台" in rows[-1].implication
    assert "末周销量落后1 台" in rows[0].comparison


def test_price_reversal_and_equal_price_scenarios_use_exact_revenue():
    snap = snapshot(A=weekly("A", 3, [0, 1, 2, 0], [120, 100, 130, 120]),
                    X=weekly("X", 20, 10, 90, 120), Y=weekly("Y", 15, 10, 90, 110))
    snap.catalog.retail["A"][6] = snap.catalog.retail["A"][6].model_copy(update={"amount": D("260.01")})
    book = ledger(snap, "AXY", CHANNEL)
    # 360.01 / 3 rounds to 120.00. Reconstructing revenue from that price loses a cent.
    assert book.trades[0].price == 120 and book.trades[0].latest == 0
    assert [(s.comparison_sku, s.minimum_units) for s in book.scenarios if s.price == 90] == [("X", 5), ("Y", 5)]
    obs, decision, _ = market(book)
    assert all(o.role == "价格防御" and "跟价缺少支持" in o.response for o in obs)
    assert "暂不全面跟价" in decision and "不预测销量或利润" in standing(book)
    for row in ranked(book):
        assert "反转" in row.comparison and "至少需售5 台，增加2 台" in row.implication


@pytest.mark.parametrize("sku,week,field", [("A", 0, "amount"), ("X", 1, "quantity"), ("X", 6, "amount")])
def test_incomplete_weeks_cannot_trigger_or_leak_a_price_decision(sku, week, field):
    snap = snapshot(A=weekly("A", 10, 9), X=weekly("X", 10, [10, 11, 12, 13], [100, 90, 80, 70]))
    rows = snap.catalog.retail[sku]
    rows[week] = rows[week].model_copy(update={field: None})
    book = ledger(snap, "AX", CHANNEL)
    obs, decision, _ = market(book)
    assert obs[0].role == "产品跟踪" and not obs[0].complete and not obs[0].escalation
    assert not book.samples and "暂缓" in decision and "所选" not in standing(book)
    assert not any(s.comparison_sku for s in book.scenarios)
    row, = ranked(book)
    assert row.product == "核心产品对手" and not row.signals and "跟至" not in row.implication


def test_selected_and_fixed_shares_can_move_in_opposite_directions():
    snap = snapshot(A=weekly("A", 10, 8), X=weekly("X", 10, 2), Y=weekly("Y", 5, 30))
    book = ledger(snap, "AX", CHANNEL)
    assert book.samples[0].own_share_pct == (40, 20, 20)
    assert "50.00%变为80.00%" in standing(book) and "方向相反" in standing(book)
    snap.catalog.retail["Y"] = weekly("Y", 5, [1, 1, 5, 9])
    book = ledger(snap, "AX", CHANNEL)
    assert book.samples[0].own_share_pct == (40, D("57.14"), D("42.11"))
    detail = market(book)[2]
    assert "末周低于本期" in detail and "份额提升不能视作销量增长" in detail


def test_real_volume_gain_and_falling_relative_price_keep_the_watch():
    snap = snapshot(A=weekly("A", 10, 8, 110), X=weekly("X", 8, [8, 9, 10, 11], [120, 110, 100, 90], 120))
    book = ledger(snap, "AX", CHANNEL)
    own, peer = book.trades
    assert (own.current, peer.current, peer.gap) == (32, 38, D("6.32"))
    assert book.scenarios[0].minimum_units == 34
    obs, action, _ = market(book)
    assert obs[0].role == "连续竞争压力" and "连续承压" in action


def test_higher_priced_watch_is_not_a_reason_to_match_and_price_loss_is_relative():
    snap = snapshot(A=weekly("A", 10, 8), X=weekly("X", 10, [10, 11, 12, 13], [130, 120, 110, 105], 90))
    book = ledger(snap, "AX", CHANNEL)
    obs, decision, _ = market(book)
    assert obs[0].role == "连续竞争压力" and "守住现价" in decision
    assert "本款转为更便宜" in ranked(book)[0].comparison
    assert "降50.00 元需售64 台" in standing(book)
    snap.catalog.retail["X"] = weekly("X", 20, 12, 80, 90)
    row, = ranked(ledger(snap, "AX", CHANNEL))
    assert "价格优势扩大，销量优势却缩小" in row.comparison


def test_multiple_defended_reasons_survive_decision_reordering():
    snap = snapshot(A=weekly("A", 10, 10), X=weekly("X", 2, 2), Y=weekly("Y", 4, 4))
    book = ledger(snap, "AXY", CHANNEL)
    decisions = [Obj(kind="主推", subjects=("A", "X")), Obj(kind="守住", subjects=("A", "X")),
                 Obj(kind="主推", subjects=("A", "Y"))]
    rows = ranked(book, core=None, decisions=decisions)
    assert [r.sku for r in rows if r.product == "核心产品对手"] == ["X"]
    assert rows == ranked(book, core=None, decisions=decisions[::-1])


def test_zero_is_reported_and_not_a_price_or_a_missing_week():
    snap = snapshot(A=weekly("A", 0, 5), X=weekly("X", 0, 0))
    book = ledger(snap, "AX", CHANNEL)
    assert book.samples[0].own_share_pct == (None, 100, 100)
    assert not book.trades[1].missing and book.trades[1].price is None
    assert "销量为零" in ranked(book)[0].comparison
    assert "无成交转为有成交" in market(book)[2] and "暂缓" in market(book)[1]


def test_shared_peak_and_ties_without_implied_lead():
    snap = snapshot(A=weekly("A", 10, [2, 2, 14, 2]), X=weekly("X", 8, [3, 3, 11, 3]))
    book = ledger(snap, "AX", CHANNEL)
    row, = ranked(book)
    assert row.implication.count("双方同时剔除") == 1
    assert "26W07售出11 台" in row.implication and "对方领先3 台" in row.implication
    assert "仍领先" not in row.implication and "反而领先" not in row.implication


def test_extra_offers_use_own_budget_not_roster_extremes_and_keep_peak_separate():
    snap = snapshot(A=weekly("A", 20, 20), X=weekly("X", 10, 10, 200),
                    B=weekly("B", 2, 1, 110), C=weekly("C", 1, 2, 89),
                    D=weekly("D", 1, [1, 50, 1, 1], 120), E=weekly("E", 2, 8, 115),
                    F=weekly("F", 21, 21, 111), U=weekly("U", 1, 500, 1))
    for s in "BCF":
        snap.category_pack.cards[s]["segment"] = "larger"
    book = ledger(snap, "AX", CHANNEL)
    products = [Obj(sku="A", lead=["防护"]), Obj(sku="X")]
    before = book.model_dump()
    extras = {a.sku: a for a in adjacent(snap, products, book)}
    assert set(extras) == set("BCDE")
    assert extras["B"].reasons == ("其他规格同预算替代",)
    assert extras["C"].reasons == ("同卖点低价",)
    assert "同档销量增长" in extras["E"].reasons
    assert "同档销量增长" not in extras["D"].reasons and "同档单周集中放量待核" in extras["D"].reasons
    assert book.model_dump() == before and book.samples[0].count == 4
    snap.catalog.retail["A"].pop()
    assert not adjacent(snap, products, ledger(snap, "AX", CHANNEL))


@pytest.mark.parametrize("problem", ["duplicate", "foreign", "missing", "channel", "closed", "identity"])
def test_extra_offers_and_fixed_sample_reject_the_same_unusable_rows(problem):
    snap = snapshot(A=weekly("A", 10, 10), X=weekly("X", 10, 10), B=weekly("B", 10, 50, 80))
    rows = snap.catalog.retail["B"]
    if problem == "duplicate":
        rows.append(rows[1])
    elif problem == "foreign":
        rows[2] = rows[2].model_copy(update={"sku": "X"})
    elif problem == "missing":
        rows.pop(2)
    elif problem == "channel":
        rows[1] = rows[1].model_copy(update={"channel": "门店"})
    elif problem == "closed":
        snap.category_pack.cards["B"]["limits"] = ["unresolved"]
    else:
        snap.catalog.products["B"] = snap.catalog.products["A"]
    book = ledger(snap, "AX", CHANNEL)
    assert not complete_rows(snap, "B", CHANNEL, WEEKS) and book.samples[0].count == 2
    assert not adjacent(snap, [Obj(sku="A", lead=["防护"]), Obj(sku="X")], book)


def test_ledger_rejects_wrong_role_duplicates_and_mixed_rows():
    snap = snapshot(A=weekly("A", 10, 10), X=weekly("X", 10, 12), U=weekly("U", 10, 12))
    for ids in ("XA", "AXX", "AU"):
        with pytest.raises(ValueError, match="名单"):
            ledger(snap, ids, CHANNEL)
    snap.catalog.retail["X"] = snap.catalog.retail["U"]
    with pytest.raises(ValueError, match="机型不符"):
        ledger(snap, "AX", CHANNEL)


def test_matching_labels_and_disputed_claims_do_not_establish_shared_positioning():
    snap = snapshot(A=weekly("A", 10, 10), X=weekly("X", 10, 10), B=weekly("B", 2, 2, 95))
    card = snap.category_pack.cards["B"]
    card["segment"] = "other"
    snap.category_pack.topics["J"] = "防护"
    card["fields"] = {"J": {"level": "lead"}}
    products = [Obj(sku="A", lead=["防护"]), Obj(sku="X")]
    book = ledger(snap, "AX", CHANNEL)
    assert not adjacent(snap, products, book)
    card.update(source="g", fields={"K": dict(level="lead", reasons=["H1"])},
                evidence_scope=dict(version=1, sku="B", source="g", closed=False, paths={}, slots=[], fields=[],
                                    priority=[], holds=[], disputed=["H1"], compare_only=["H1"], background=[]))
    assert not adjacent(snap, products, book)
    card["evidence_scope"].update(priority=["H1"], disputed=[], compare_only=[])
    assert adjacent(snap, products, book)[0].shared_topics == ("防护",)


def test_style_cohort_does_not_depend_on_order_of_conflicting_registrations():
    snap = snapshot(A=weekly("A", 10, 10), X=weekly("X", 10, 10), B=weekly("B", 5, 1))

    def style(value):
        return Obj(kind="parameter", field="product_style", value=value,
                   label="款式", boundary="整机", evidence_id=value)

    snap.category_pack.decision_sources = {"A": [style("单门")], "X": [style("单门")],
                                           "B": [style("单门"), style("双门")]}
    segment, styles = ledger(snap, "AX", CHANNEL).samples
    assert segment.count == 3 and styles.count == 2 and styles.own_share_pct == (50, 50, 50)
    snap.category_pack.decision_sources["B"].reverse()
    assert ledger(snap, "AX", CHANNEL).samples == (segment, styles)


def test_adjacent_evidence_includes_only_the_named_rivals_linked_claims_and_reported_prices():
    snap = snapshot(A=weekly("A", 10, 12), X=weekly("X", 10, 13), B=weekly("B", 7, [7, 0, 9, 21], [84, 83, 82, 81]),
                    U=weekly("U", 7, 200))
    accepted = Obj(kind="claim", value="冷暖分开调节", label="调节", evidence_id="B:1", links=[1])
    snap.category_pack.decision_sources = {
        "B": [accepted, Obj(kind="claim", links=[], value="无关联"), Obj(kind="parameter")],
        "U": [Obj(kind="claim", value="无权访问", label="设置", evidence_id="U:1", links=[1])]}
    book = ledger(snap, "AX", CHANNEL)
    offer, = adjacent(snap, [Obj(sku="A", lead=["防护"]), Obj(sku="X")], book)
    assert offer.sku == "B" and offer.passages == (("B:1", "冷暖分开调节"),)
    assert offer.weekly_prices == (D("84.00"), None, D("82.00"), D("81.00"))
