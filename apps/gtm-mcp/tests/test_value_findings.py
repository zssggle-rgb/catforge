"""PR-03. Synthetic, independent checks of map-wide findings and the actual SDK contract."""

import asyncio
import json
import shutil
import subprocess
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli, product_value
from catforge_gtm.catalog import Material, Weekly, canonical_hash
from catforge_gtm.categories import RoutingError
from catforge_gtm.market_size import SizingFilter, channel_sizes, read_market_study
from catforge_gtm.product_value import ValueRetailIndex, read_value_study
from catforge_gtm.product_value_report import ValueMapRequest, collect_value_pages, get_product_value_map
from catforge_gtm.semantic import Definition, Profile, Relation
from catforge_gtm.value_findings import rank_values
from test_product_value import bundle, sized, snap, valued
from test_transport import client


def query(**kwargs):
    return ValueMapRequest(**(dict(category_code="REFRIGERATOR", rank_by="revenue") | kwargs))


def report(snap, **kwargs):
    return get_product_value_map({"REFRIGERATOR": snap}, query(**kwargs))


def sale(sku, qty, amount, week="26W03"):
    return Weekly(sku=sku, week=week, channel="电商", quantity=qty, amount=amount,
                  source="fixture", evidence_id=f"{week}-{sku}")


def claim(snap, sku, code):
    p = snap.knowledge.profiles.setdefault(sku, Profile())
    p.covered.add("claim")
    node, column = "claim:" + code, sku + ":" + code
    p.definitions[node] = Definition(domain="claim", node=node, kind="common_selling_point", code=code,
                                     title=code, attributes={"sample": 1.0})
    material = Material(evidence_id=column, kind="selling_point", source="test", value="节能")
    snap.catalog.materials[sku] = (*snap.catalog.materials.get(sku, ()), material)
    p.relations.extend((
        Relation(domain="claim", source=snap.catalog.products[sku].node, target=node, name="具有通用卖点",
                 evidence={"source_ids": [column]}),
        Relation(domain="claim", source=column, target=node, name="表达", evidence={"quote": "节能"}),
    ))


@pytest.fixture
def tied(sized):
    sized = replace(sized, catalog=deepcopy(sized.catalog), knowledge=deepcopy(sized.knowledge))
    sized.knowledge.versions["claim"] = sized.knowledge.versions["parsed"]
    for code, skus in (("V0", "A"), ("V1", "AB"), ("V2", "BX"), ("V3", "Y")):
        for sku in skus:
            claim(sized, sku, code)
    sized.catalog.retail = {
        "A": (sale("A", 2, 4000), sale("A", 0, 0, "26W02")),
        "B": (sale("B", 3, 9000),), "X": (sale("X", 1, 4000), sale("X", 0, 0, "26W02")),
        "Y": (sale("Y", 1, 20000),), "Z": (sale("Z", None, 49),),
    }
    return sized


def test_whole_order_uses_prior_union_for_ties_and_boolean_sets(tied):
    data = report(tied, limit=1, compare_codes=["V1", "V2"])
    a = data.analysis
    assert data.values[0].definition.code == "V0" and a.rankings[0].rows[0].key == "V3"
    assert data.summary.startswith("指定的「V1」与「V2」共覆盖 3 款") and "V3" in data.summary and data.next_offset == 1
    rows = {r.key: r for r in a.rankings[0].rows}
    assert [r.rank for r in rows.values()] == [1, 2, 2, 4]
    assert rows["V1"].added.skus == ("A", "B") and rows["V2"].added.skus == ("B", "X")
    assert rows["V0"].added.skus == () and rows["V0"].added.current.revenue is None
    assert rows["V1"].added.current.revenue == rows["V2"].added.current.revenue == 13000
    assert rows["V1"].channel.growth.matched_skus == 1 and rows["V1"].channel.growth.revenue_pct is None
    pair = a.overlap
    assert pair.intersection.skus == ("B",) and pair.intersection.channels[0].current.revenue == 9000
    assert pair.union.skus == ("A", "B", "X") and pair.union.channels[0].current.revenue == 17000
    assert pair.union.channels[0].current.units == 6 and pair.union.channels[0].growth.matched_skus == 2
    assert pair.left_only.skus == ("A",) and pair.right_only.skus == ("X",)
    assert pair.left_only.channels[0].current.units == 2 and pair.right_only.channels[0].current.units == 1
    assert data.retail[0].channel.current.revenue == 37049
    assert a.review_missing.channels[0].current.revenue == 49 and a.review_missing.channels[0].current.units is None
    units = report(tied, rank_by="units", compare_codes=["V2", "V1"]).analysis
    assert units.rankings[0].rows[0].key == "V1" and units.overlap.left_only == pair.right_only
    assert units.overlap.union == pair.union
    breadth = report(tied, rank_by="members").analysis.rankings[0].rows
    assert [(row.key, row.score, row.rank) for row in breadth[:2]] == [("V1", 2, 1), ("V2", 2, 1)]


def test_same_title_on_different_column_preserves_parent_and_requires_original(valued):
    claim(valued, "A", "NEW")
    data = report(valued, value_title="NEW")
    assert data.matches == 0 and not data.analysis.groups and data.selected.members == 1
    assert data.analysis.solution_unknown.skus == ("A",)
    assert data.analysis.solution_unknown.channels[-1].current.revenue == data.retail[-1].channel.current.revenue == 300
    selected = report(valued, value_code="VALUE1")
    assert selected.analysis.solution_unknown.skus == ("B",)
    assert selected.analysis.groups[0].skus == ("A", "X")
    assert selected.retail[-1].channel.current.revenue - selected.solutions[0].retail[-1].channel.current.revenue == Decimal("99.999")
    assert selected.analysis.rankings[-1].rows[0].detail.example.solution.question_nodes
    a = valued.knowledge.profiles["A"]
    a.relations[-1] = a.relations[-1].model_copy(update={"evidence": {"quote": "杜撰"}})
    with pytest.raises(ValueError, match="厂家原栏"):
        report(valued)


def test_separate_reporting_and_opposite_directions(valued):
    valued.catalog.retail = {
        "A": (sale("A", 2, 200, "26W02"), sale("A", 1, 100)),
        "B": (sale("B", None, 501),),
        "X": (sale("X", 5, None),),
    }
    data = report(valued)
    first = data.analysis.rankings[0].rows[0]
    assert first.opposite == ("units", "revenue")
    assert (first.channel.current.units_cells, first.channel.current.revenue_cells) == (2, 2)
    assert first.channel.current.units == 6 and first.channel.current.revenue == 601
    assert first.channel.growth.revenue_pct == -50 and "观察净变化为销量4台、销额401元，与同款方向相反" in data.text()
    assert first.detail.bands.leading[0].label == "厨房 · 高" and first.detail.bands.sensitive
    missing = report(replace(valued, market_bands=None))
    current = missing.analysis.rankings[0].rows[0]
    assert not current.detail.bands.leading and not current.detail.bands.available
    assert current.detail.bands.unassigned.revenue == 601 and current.channel == first.channel
    assert not report(valued, weeks=2).windows.previous
    valued.catalog.retail["A"] *= 2
    with pytest.raises(ValueError, match="重复"):
        report(valued)


def test_repeated_opposites_beyond_the_page_do_not_require_hidden_details(tied):
    tied.catalog.retail = {
        "A": (sale("A", 2, 200, "26W02"), sale("A", 1, 100)),
        "B": (sale("B", 4, 400),),
    }
    for code in ("V4", "V5"):
        for sku in ("A", "B"):
            claim(tied, sku, code)
    data = report(tied, limit=1)
    rows = data.analysis.rankings[0].rows
    assert all(r.opposite == ("units", "revenue") for r in rows[:3])
    assert not rows[2].detail and "方向相反" in data.text()


def test_representative_uses_larger_paid_amount_across_tied_bands(valued):
    valued.catalog.retail = {
        "A": (sale("A", 1, 50, "26W02"), sale("A", 1, 150)),
        "B": (sale("B", 2, 100),),
    }
    detail = report(valued, weeks=2).analysis.rankings[0].rows[0].detail
    assert len(detail.bands.leading) == 2 and detail.example.band == "厨房 · 高"
    assert detail.example.sales_evidence == ("26W03-A",)


@pytest.mark.parametrize("filters", [{}, {"view": "members"}, {"view": "members", "value_code": "VALUE1"},
                                     {"value_code": "VALUE1"}])
def test_ranked_pages_reject_gaps_repetition_and_scope_switches(valued, filters):
    q = query(limit=1, **filters)

    def read(request):
        return get_product_value_map({"REFRIGERATOR": valued}, request)

    first = read(q)
    rows = collect_value_pages(first, q, read, limit=2)
    all_rows = read(query(limit=15, **filters))
    assert rows == (all_rows.values or all_rows.solutions or all_rows.members)
    assert collect_value_pages(first, q, read, limit=1) == rows
    if first.next_offset is not None:
        with pytest.raises(ValueError):
            collect_value_pages(first, q, lambda _: first)
        with pytest.raises(ValueError):
            collect_value_pages(first.model_copy(update={"next_offset": None}), q, read)
        with pytest.raises(ValueError):
            collect_value_pages(first, q, lambda req: read(req).model_copy(update={"version": "wrong"}))
        with pytest.raises(ValueError):
            collect_value_pages(first, q, lambda req: read(req).model_copy(update={"weekly_edition":
                first.weekly_edition.model_copy(update={"version": "b"*64})}))


def test_reject_tampered_complete_membership_and_selectors(valued, monkeypatch):
    for invalid in (dict(value_title="未知"), dict(compare_codes=["VALUE1", "V3"]),
                    dict(compare_codes=["VALUE1", "VALUE1"]), dict(brand="example"), dict(channel="电商"),
                    dict(rank_by=None, value_title="VALUE1"), dict(value_title="VALUE1", value_code="VALUE1")):
        with pytest.raises((RoutingError, ValueError)):
            report(valued, **invalid)
    source, study = read_value_study(valued)
    assert len(source.members) == len(study.market_map.members)
    assert rank_values(source, study, query()).rankings == report(valued).analysis.rankings
    broken = study.market_map.model_copy(update={"members": study.market_map.members[:-1]})
    monkeypatch.setattr("catforge_gtm.product_value.read_market_study",
                        lambda *a, **kw: study.model_copy(update={"market_map": broken}))
    with pytest.raises(ValueError, match="完整授权"):
        report(valued)


@pytest.fixture
def long_window(valued):
    weeks = tuple(f"26W{i:02}" for i in range(1, 27))
    valued.catalog.retail = {
        sku: tuple(Weekly(sku=sku, channel=channel, week=w, source="fixture", evidence_id=f"{sku}:{channel}:{w}",
                          quantity=None if sku == "B" and i == 15 else i % 3,
                          amount=None if sku == "X" and i == 16 else i * 20)
                   for i, w in enumerate(weeks) for channel in ("电商", "另渠道") if sku != "X" or i != 24)
        for sku in ("A", "B", "X", "Y")
    }
    return replace(valued, weekly_edition=valued.weekly_edition.model_copy(update={"weeks": weeks}))


def test_index_matches_full_scan_receipts_across_windows_and_groups(long_window, monkeypatch):
    cases = [dict(weeks=13), dict(weeks=13, value_code="VALUE1"), dict(weeks=13, view="members"),
             dict(weeks=4, rank_by="units", compare_codes=["VALUE2", "VALUE1"]), dict(weeks=1, rank_by="members")]
    indexed = [report(long_window, **args).model_dump_json() for args in cases]

    def full(index, skus):
        return index.study, tuple(m for m in index.study.market_map.members if m.sku in skus)

    # The prior unindexed implementation always sent the original full study
    # to MR-04, even for a singleton solution or a directional difference.
    monkeypatch.setattr(ValueRetailIndex, "retail", lambda index, skus: product_value._retail(*full(index, skus)))
    monkeypatch.setattr(ValueRetailIndex, "channels", lambda index, skus: channel_sizes(*full(index, skus)))
    assert indexed == [report(long_window, **args).model_dump_json() for args in cases]


def test_index_scans_once_and_only_passes_member_cells_to_mr04(long_window, monkeypatch):
    study = read_market_study(long_window, SizingFilter(weeks=13))
    # Deliberately interleave channels and SKUs. Concatenating by SKU would
    # change both the SHA and the first three examples.
    rows = tuple(sorted(study.observations, key=lambda r: (r.week, r.channel, r.sku), reverse=True))
    full = study.model_copy(update={"observations": rows})
    scans, calls = [], []

    class Counted(tuple):
        def __iter__(self):
            scans.append(len(self))
            return super().__iter__()

    def measured(subset, members):
        expected = {m.sku for m in members}
        assert subset.observations == tuple(r for r in rows if r.sku in expected)
        calls.append(len(subset.observations))
        return channel_sizes(subset, members)

    empty = ValueRetailIndex(full.model_copy(update={"observations": ()}))
    assert all(r.channel.current.observed_cells == 0 for r in empty.retail(("A", "B")))
    monkeypatch.setattr(product_value, "channel_sizes", measured)
    index = ValueRetailIndex(full.model_copy(update={"observations": Counted(rows)}))
    for _ in range(1000):
        for sku in ("A", "B", "X", "Y", "Z"):
            index.retail((sku,))
    pair = index.retail(("B", "A"))
    assert index.retail(("A", "B")) is pair
    for skus in (("A", "B"), ("X", "Y"), ("Z",), ()):
        members = tuple(m for m in study.market_map.members if m.sku in skus)
        assert index.channels(skus) == channel_sizes(full, members)
    assert scans == [len(rows)] and calls == [52, 52, 50, 52, 0, 104, 102, 0]
    with pytest.raises(ValueError, match="授权"):
        index.retail(("other",))
    with pytest.raises(ValueError, match="重复"):
        ValueRetailIndex(full.model_copy(update={"observations": (*rows, rows[0])}))


@pytest.mark.skipif(not shutil.which("node"), reason="Node is supplied in GTM CI")
def test_mcp_receipts_reach_cards_and_original_answers(valued, tied):
    async def read(snapshot, inputs):
        cases = []
        async with client(cli.application(snapshot, "fixture")) as session:
            for args in inputs:
                validate(args, cli.VALUE_MAP.inputSchema)
                response = await session.call_tool(cli.VALUE_MAP.name, args)
                assert not response.isError, response.content
                data = response.structuredContent
                validate(data, cli.VALUE_MAP.outputSchema)
                if not args.get("rank_by"):
                    assert "analysis" not in data
                    legacy = {key: val for key, val in data.items() if key not in
                              ("schema_version", "analysis_id", "reply", "generation", "report", "gaps", "follow_ups", "provenance")}
                    request = dict(category_code="REFRIGERATOR", value_code=None, view="solutions", week=None,
                                   weeks=1, compare_week=None, offset=0, limit=5, displayed_summary=None)
                    assert data["analysis_id"] == canonical_hash(["suggestions-v1", "ValueMapPage", legacy, request,
                        data["report"], data["follow_ups"], data["provenance"]["evidence"]])
                    continue
                answers = []
                for row in data["follow_ups"]:
                    follow = dict(question=row["question"], analysis_id=data["analysis_id"])
                    reply = await session.call_tool(cli.VALUE_MAP.name, args | dict(version=data["version"], follow_up=follow))
                    assert not reply.isError and reply.structuredContent["reply"] == row
                    answers.append(reply.structuredContent["reply"])
                cases.append([args, data, answers])
        return cases

    original = dict(category_code="REFRIGERATOR", view="solutions", rank_by="revenue", weeks=1)
    cases = asyncio.run(read(valued, [dict(category_code="REFRIGERATOR"), original, original | dict(limit=1),
        original | dict(value_code="VALUE1"), original | dict(view="members", value_title="VALUE1"),
        original | dict(rank_by="members", weeks=2)]))
    cases.extend(asyncio.run(read(replace(valued, market_bands=None), [original])))
    cases.extend(asyncio.run(read(tied, [original | dict(compare_codes=["V1", "V2"])])))
    script = """
      import { readFileSync } from "node:fs";
      import assert from "node:assert/strict";
      import study from "./studies/PR-03.mjs";
      import { dispatch } from "./dispatch.mjs";
      import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
      import { managerCard } from "../feishu-expert/card.mjs";
      for (const [args, data, answers] of JSON.parse(readFileSync(0, "utf8"))) {
        const ctx = {args, category: args.category_code, question: "PR-03"};
        assert.equal(study.verify(data, ctx), true);
        const card = study.present(data, ctx);
        assert.deepEqual(card.subjects, []);
        if (args.compare_codes) assert.equal(card.primary[0].label, "交并与双向新增");
        if (args.value_code) assert.ok(card.primary.some(r => r.label.endsWith("全部方案")));
        const bad = [
          x => x.version = "stale",
          x => x.analysis.parent_skus.pop(),
          x => x.analysis.rankings[0].rows[0].added.skus.push("ghost"),
          x => x.windows.current[0] = "26W01",
          x => x.report.findings[0].evidence_refs.reverse().push("E1"),
          x => x.provenance.evidence[0].field_path = "/analysis/groups",
          x => x.follow_ups[0].answer = "another",
          x => x.retail[0].channel.current.revenue = "0",
          x => x.next_offset = 50,
        ];
        for (const change of bad) {
          const copy = structuredClone(data);
          change(copy);
          assert.throws(() => study.verify(copy, ctx));
        }
        if (args.limit || args.value_code || args.value_title || args.compare_codes || args.weeks !== 1) continue;
        const read = (tool, request) => {
          const result = structuredClone(data);
          if (request.follow_up) result.reply = answers.find(x => x.question === request.follow_up.question);
          else assert.deepEqual(request, args);
          return captureReceipt(tool, request, result);
        };
        const signal = new AbortController().signal;
        const prompt = "冰箱产品现在主要在提供哪些价值？每种价值对应多大生意？";
        const opts = {modules:new Map([["PR-03", study]]), read, pick:() => "PICK 0 1 2"};
        const brief = await dispatch(prompt, signal, opts);
        assert.match(JSON.stringify(managerCard(brief)), /同款|销额/);
        const saved = followEvidence(brief);
        assert.deepEqual(saved.order, [2,1,3]);
        for (const [i, item] of brief.followUps.entries()) {
          const pick = {number: i + 1, question:item.question};
          assert.deepEqual(await resolveFollow(saved, pick, signal, read), item);
          assert.deepEqual(await resolveFollow(structuredClone(saved), pick, signal, read), item);
        }
        assert.equal((await dispatch(prompt, signal, {...opts, pick:()=> "PICK 99 9 9"})).actionSource, "default");
      }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], input=json.dumps(cases), text=True, check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer")
