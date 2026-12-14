"""Synthetic graph releases only. No live examples or model calls."""

import hashlib
import json
from decimal import Decimal

import pytest

from catforge_gtm.catalog import Grant, Selector, canonical_hash, read_facts
from catforge_gtm.comparison import ProductComparison, compare_products
from catforge_gtm.conditions import Budget, Dimension, Drawer, Scenario
from test_knowledge import OTHER, OWN, PEER, bundle, load


@pytest.fixture
def snapshot(tmp_path, bundle):
    return load(tmp_path, bundle())


def alter(snap, sku, *, number=None, axis=None, text=None, repeat=False):
    # Focused rule tests after T2. The end-to-end test below uses the intact verified graph.
    questions = snap.knowledge.profiles[sku].questions
    q = questions[0]
    p = q.paths[0]
    if axis is not None:
        p = p.model_copy(update={"common": axis})
    if text is not None:
        p = p.model_copy(update={"response": text, "quote": text})
    questions[0] = q.model_copy(update={"number": number or q.number, "paths": (p, p) if repeat else (p,)})


def test_real_reader_keeps_columns_local_roles_and_conditions(snapshot):
    pair = compare_products(snapshot, OWN, OTHER, version=snapshot.version)
    assert ProductComparison.model_validate_json(pair.model_dump_json()) == pair
    assert pair.scope == snapshot.scope and pair.editions["battlefield"].version == "v1"
    row, = pair.rows
    assert row.basis == "shared_axis" and row.both_top3 == row.both_top5 == ("CR1",)
    item, = pair.left.questions
    assert item.question.assignment == "未归入本市场目录" and item.question.paths[0].support == "声明"
    assert item.columns == tuple(c.evidence_id for c in pair.left.columns if c.slot == 4)
    assert item.ranks == (1,) and item.confidence == "direct"
    assert pair.left.by_role["核心选购因素"].top3 == 1
    assert pair.left.unlinked_columns and pair.parameters["energy_level"].comparison == "unknown"
    assert not pair.scenarios
    with pytest.raises(ValueError, match="版本"):
        compare_products(snapshot, OWN, OTHER, version="earlier")
    for second in (OWN, Selector(role="competitor", value="A"), Selector(role="competitor", value="C")):
        with pytest.raises(ValueError):
            compare_products(snapshot, OWN, second)
    with pytest.raises(ValueError):
        compare_products(snapshot, OTHER, OWN)


def test_hidden_and_missing_are_not_absences(tmp_path, bundle):
    data = bundle()
    snap = load(tmp_path, data)
    peer = compare_products(snap, OWN, PEER)
    assert peer.rows[0].basis == "coverage_unknown" and "battlefield_missing" in peer.right.gaps
    assert compare_products(snap, PEER, OWN).rows[0].right == "Q1"
    data["grant"]["evidence"] = False
    with pytest.raises(ValueError, match="授权"):
        compare_products(load(tmp_path, data), OWN, OTHER)


def test_axis_not_question_number_or_phrase_and_no_greedy_match(snapshot):
    alter(snapshot, "X", axis=("CR2",))
    pair = compare_products(snapshot, OWN, OTHER)
    assert [r.basis for r in pair.rows] == ["no_counterpart"] * 2
    alter(snapshot, "A", axis=())
    assert compare_products(snapshot, OWN, OTHER).rows[0].basis == "unmapped"
    alter(snapshot, "A", axis=("CR2", "CR3"), number="Q9", repeat=True)
    result = compare_products(snapshot, OWN, OTHER)
    assert result.rows[0].left == "Q9" and result.rows[0].right == "Q1"
    assert result.left.by_role["核心选购因素"].top5 == 1
    questions = snapshot.knowledge.profiles["X"].questions
    questions.append(questions[0].model_copy(update={"number": "Q2"}))
    rows = compare_products(snapshot, OWN, OTHER).rows
    assert [r.basis for r in rows] == ["ambiguous"] * 3
    assert rows[0].candidates == ("Q1", "Q2") and rows[2].candidates == ("Q9",)
    assert not any(r.both_top5 for r in rows)


def test_cross_path_promotion_and_missing_source(snapshot):
    questions = snapshot.knowledge.profiles["A"].questions
    q = questions[0]
    new = q.paths[0].model_copy(update={"common": ("CR2",)})
    missing = q.paths[0].model_copy(update={"evidence_ids": ("lost",)})
    questions[0] = q.model_copy(update={"paths": (new, missing)})
    pair = compare_products(snapshot, OWN, OTHER)
    assert pair.left.questions[0].ranks == (1,) and not pair.rows[0].both_top5
    assert pair.left.questions[0].unresolved == ("lost",)
    assert pair.left.by_role["核心选购因素"].incomplete == 1
    snapshot.knowledge.parameters["energy_level"]["status"] = "已确认"
    assert compare_products(snapshot, OWN, OTHER).parameters["energy_level"].comparison == "same_recorded_value"


def test_t7_t8_share_direction_and_rank_rules(snapshot):
    cols = snapshot.catalog.materials["X"]
    snapshot.catalog.materials["X"] = tuple(m.model_copy(update={"display_rank": 5}) if m.slot == 4 else m
                                            for m in cols)
    external = compare_products(snapshot, OWN, OTHER)
    assert external.rows[0].both_top3 == () and external.rows[0].both_top5 == ("CR1",)
    snapshot.catalog.grant = Grant(own={"A", "X"}, evidence=True)
    sibling = Selector(role="own", value="X")
    family = compare_products(snapshot, OWN, sibling)
    assert family.rows == external.rows and family.other_role == "own"
    assert compare_products(snapshot, sibling, OWN).left == external.right


def test_display_metadata_and_indirect_claim_are_not_filled_in(snapshot):
    snapshot.catalog.materials["A"] = tuple(
        m.model_copy(update={"display_rank": None, "role": "商详卖点"}) if m.slot == 4 else m
        for m in snapshot.catalog.materials["A"])
    result = compare_products(snapshot, OWN, OTHER)
    assert result.left.questions[0].confidence == "incomplete" and not result.rows[0].both_top5
    questions = snapshot.knowledge.profiles["X"].questions
    p = questions[0].paths[0].model_copy(update={"response": "60cm宽"})
    questions[0] = questions[0].model_copy(update={"paths": (p,)})
    assert screen(snapshot, width(65)).right.status == "unknown"
    profile = snapshot.knowledge.profiles["A"]
    original = next(r for r in profile.relations if r.name == "提炼自")
    profile.relations.append(original.model_copy(update={"target": "another-column"}))
    with pytest.raises(ValueError, match="歧义"):
        compare_products(snapshot, OWN, OTHER)


def screen(snap, *conditions):
    scenario = Scenario(name="example", conditions=conditions)
    return compare_products(snap, OWN, OTHER, scenarios=(scenario,)).scenarios[0]


def width(maximum):
    return Dimension(metric="body_width", maximum=maximum, unit="cm")


def test_dimensions_boundaries_conflicting_and_missing(snapshot):
    alter(snapshot, "A", text="622mm宽度")
    alter(snapshot, "X", text="68厘米黄金宽度")
    result = screen(snapshot, width("62.20"))
    assert result.eligible == "left_only" and result.left.checks[0].excess == 0
    assert result.right.checks[0].excess == Decimal("5.8")
    assert screen(snapshot, width(68)).eligible == "both"
    assert screen(snapshot, width(60)).eligible == "neither"
    depth = Dimension(metric="body_depth", maximum=700, unit="mm")
    mixed = screen(snapshot, depth, width(65))
    assert mixed.left.status == "unknown" and mixed.right.status == "fail" and mixed.eligible == "unknown"
    questions = snapshot.knowledge.profiles["A"].questions
    p = questions[0].paths[0]
    extra = p.model_copy(update={"response": "80cm宽", "quote": "80cm宽"})
    questions[0] = questions[0].model_copy(update={"paths": (p, extra)})
    assert screen(snapshot, width(65)).left.checks[0].reason == "conflicting"
    for text in ("5mm厚盖板", "60cm机身深度", "约60cm宽", "60cm宽抽屉", "60cm宽柜口"):
        alter(snapshot, "A", text=text)
        assert screen(snapshot, width(65)).left.status == "unknown"
    alter(snapshot, "A", text="开门90°可取出整个抽屉")
    alter(snapshot, "X", text="开门90度不可完整取出抽屉")
    assert screen(snapshot, Drawer(metric="drawer_removal_90")).eligible == "left_only"


def test_invalid_and_duplicate_limits(snapshot):
    for kwargs in (dict(maximum=0, unit="cm"), dict(maximum=10, unit="m"), dict(maximum="nan", unit="mm")):
        with pytest.raises(ValueError):
            Dimension(metric="body_width", **kwargs)
    for limits in ((), (width(50), width(55))):
        with pytest.raises(ValueError):
            screen(snapshot, *limits)
    scenario = Scenario(name="one", conditions=(width(50),))
    with pytest.raises(ValueError):
        compare_products(snapshot, OWN, OTHER, scenarios=(scenario, scenario))


def price_release(tmp_path, scope, fault=""):
    directory = tmp_path / "facts"
    manifest = json.loads((directory / "manifest.json").read_bytes())
    for name in ("nodes", "edges"):
        path = directory / (name + ".jsonl")
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for idx, sku in enumerate(("A", "X"), 1):
            tags = [scope.project_id, scope.category_code]
            key = tags + ["checker", idx]
            uid = "competitor_prices-" + canonical_hash(key)
            if name == "nodes":
                evidence = dict(row_id=idx, source_table="checker")
                data = dict(evidence, sku=sku, model=sku + "型-1", platform="shop", platform_sku=sku,
                            match_status="matched", low_hand_price_cny="20.01" if sku == "A" else "20.00",
                            date="2026-01-02", collected_at="2026-01-02 09:00:00")
                if fault == "day":
                    data["date"] = "2026-01-01"
                if fault == "model":
                    data["model"] += "plus"
                if fault == "row":
                    data["row_id"] = 3
                if fault == "bad":
                    data["low_hand_price_cny"] = "-"
                rows.append(dict(id=uid, data=data, kind="competitor_prices", key=key, evidence=evidence))
            elif fault != "orphan":
                anchor = "sku-" + canonical_hash(tags + ["B" if fault == "cross" else sku])
                rows.append({"from": anchor, "to": uid, "kind": "sku_competitor_prices"})
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        manifest["output_sha256"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return scope.model_copy(update={"fact_manifest_hash": canonical_hash(manifest)})


def test_offer_identity_same_day_platform_and_listing(tmp_path, scope, grant):
    updated = price_release(tmp_path, scope)
    receipt = dict(brain_id=scope.instance, source=scope.source_id, manifest_sha256=updated.fact_manifest_hash,
                   status="verified", pages_missing_before=0, links_missing_before=0)
    (tmp_path / "verified.json").write_text(json.dumps(receipt))
    snapshot = load(tmp_path, dict(scope=updated.model_dump(), mode="products", facts="facts",
                                   facts_verify="verified.json", grant=grant.model_dump(mode="json")))
    catalog = snapshot.catalog
    budget = Budget(metric="offer_price", unit="CNY", maximum=20, platform="shop", day="2026-01-02",
                    left_listing="A", right_listing="X")
    result = screen(snapshot, budget)
    assert result.eligible == "right_only" and result.left.checks[0].excess == Decimal("0.01")
    assert result.right.checks[0].observations[0].offer.raw_row_id == "2"
    for change in ({"day": "2026-01-01"}, {"platform": "other"}, {"left_listing": "X"}):
        changed = Budget.model_validate({**budget.model_dump(), **change})
        assert screen(snapshot, changed).eligible == "unknown"
    first, = catalog.offers["A"]
    catalog.offers["A"] += (first.model_copy(update={"low_hand_price_cny": Decimal(18)}),)
    assert screen(snapshot, budget).left.checks[0].reason == "conflicting"


@pytest.mark.parametrize("fault", ["row", "cross", "orphan", "day", "model", "bad", "hidden"])
def test_bad_offer_link_or_unusable_observation(tmp_path, scope, grant, fault):
    updated = price_release(tmp_path, scope, fault)
    if fault in ("row", "cross", "orphan"):
        with pytest.raises(ValueError):
            read_facts(tmp_path / "facts", updated, grant)
    else:
        if fault == "hidden":
            grant = grant.model_copy(update={"evidence": False})
        assert not read_facts(tmp_path / "facts", updated, grant).offers


def test_reject_release_changed_by_new_price_batch(tmp_path, scope, snapshot):
    price_release(tmp_path, scope)
    with pytest.raises(ValueError, match="入口已切换"):
        compare_products(snapshot, OWN, OTHER)
