"""Public synthetic release. All identifiers and manufacturer statements are fixtures."""

import asyncio
import hashlib
import json

import pytest
from jsonschema import validate

from catforge_gtm.catalog import canonical_hash
from catforge_gtm.cli import TOOL, application
from catforge_gtm.impact import ImpactQuery, impact
from catforge_gtm.release import load_release
from test_release import release, save
from test_transport import client


def bundle(file, pairs=("AX", "BX", "XB"), *, members="ABX", fault="", visible=True, ranked=False):
    root = file.parent
    config = json.loads(file.read_bytes())
    scope = config["scope"]
    if not ranked:
        config.pop("rankings")
        scope.pop("algorithm")
    config["grant"]["evidence"] = visible
    config["mode"] = "choices"
    cfg = {key: scope[key] for key in ("project_id", "category_code", "snapshot", "period")}
    graph = "refrigerator-purchase-competitors"
    batch = canonical_hash([scope["project_id"], scope["category_code"], graph, "edition"])
    prefix = f"sources/{scope['project_id']}-{graph}-"
    slug = "sources/" + scope["project_id"] + "-support-current"
    stamp = canonical_hash(["upstream"])
    save(root / "support.json", dict(graph="support", manifest_sha256=stamp))
    ids = {sku: "sku-" + canonical_hash([cfg["project_id"], cfg["category_code"], sku]) for sku in members}
    lists = {sku: "list-" + sku for sku in ids}
    save(root / "review.json", dict(skus=ids, lists=lists))
    edges = [{"from": key, "to": lists[s], "evidence": [dict(relation="有选购竞品", sku=s)]}
             for s, key in ids.items()]
    seen = {s: [] for s in members}

    def source(s):
        return dict(sku=s, model=s + "型-1", priorities=[dict(evidence_id=s + "-item")])

    for a, b in pairs:
        seen[a].append(b)
        kind = "方案" if a == "X" else "场景"
        decision = dict(kind=kind, task="安装", required="空间", preference="齐平", gain="省空间", tradeoff="容量")
        detail = dict(cfg, anchor=a, peer=b, decision=decision, confidence="有条件推断",
                      types=[kind + "竞品"], route="同场景替代", limits=["核实尺寸"], reason="适用于窄柜",
                      channel=None, quote=None, sources=dict(anchor=source(a), peer=source(b)))
        if fault == "model":
            detail["sources"]["anchor"]["model"] = "wrong"
        if fault == "period":
            detail["period"] = "other"
        evidence = dict(detail=detail, release="edition", approval="approved run", review_status="已批准发布",
                        relation="同次选购竞品")
        edges.append({"from": ids[a], "to": ids[a if fault == "cross" else b], "evidence": [evidence]})
    (root / "edges.jsonl").write_text("".join(json.dumps(e) + "\n" for e in edges))
    hashes = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in ("review.json", "edges.jsonl")}
    meta = dict(graph=graph, version="edition", schema_version=1, scope=cfg, batch_key=batch, review_status="已发布",
                approval=dict(decision="approved", reference="approved run"), upstream={slug: stamp},
                counts=dict(anchors=len(members), pairs=len(pairs)), fact_manifest_hash=scope["fact_manifest_hash"],
                output_sha256=hashes)
    save(root / "manifest.json", meta)
    sha = canonical_hash(meta)
    current = dict(graph=graph, batch=batch, entry=prefix + batch + "-batch-example", version="edition",
                   review_status="已发布", manifest_sha256=sha)
    save(root / "choice.json", current)
    if fault == "receipt":
        seen["A"] = []
    save(root / "verified.json", dict(status="verified", brain_id=scope["instance"], source=scope["source_id"],
         pages_missing_before=0, links_missing_before=0, is_current=True, phase="verify", entry=current["entry"],
         current_entry=prefix + "current", manifest_sha256=sha, verified_anchors=len(ids), verified_pairs=len(pairs),
         minimum=min(map(len, seen.values())), by_sku={k: sorted(v) for k, v in seen.items()}))
    config["choices"] = dict(package=".", graph=graph, current="choice.json", verify="verified.json",
                             upstream={slug: "support.json"}, manifest_sha256=sha)
    save(file, config)
    return load_release(file)


def test_both_ways_distinct_hits_and_ranking_separation(release):
    snap = bundle(release, ranked=True)
    report = impact(snap, ImpactQuery(competitor="X", view="both"))
    assert report.status == "ok" and report.coverage.distinct_hits == 2
    assert report.coverage.own_to_competitor == 2 and report.coverage.competitor_to_own == 1
    assert report.coverage.mutual == 1 and report.coverage.by_type == {"方案竞品": 1, "场景竞品": 2}
    assert [m.direction for m in report.matches] == ["own_to_competitor", "mutual"]
    assert report.matches[0].own_to_competitor.rationale.anchor.evidence_ids == ("A-item",)
    assert report.rankings.coverage.incomplete and report.rankings.coverage.mutual == 0
    assert impact(snap, ImpactQuery(competitor="X", view="rankings")) == report.rankings
    assert impact(snap, ImpactQuery(competitor="X")).rankings is None
    with pytest.raises(PermissionError):
        impact(snap, ImpactQuery(competitor="X", own_skus=["C"]))
    with pytest.raises(ValueError):
        impact(snap, ImpactQuery(competitor="X", version="stale"))
    save(release.parent / "support.json", {})
    with pytest.raises(ValueError, match="入口已切换"):
        impact(snap, ImpactQuery(competitor="X"))


def test_coverage_hidden_and_unavailable(release):
    snap = bundle(release, ("XA",), members="AX", visible=False)
    result = impact(snap, ImpactQuery(competitor="X"))
    assert result.status == "partial" and result.uncovered_own == ("B",)
    assert result.matches[0].direction == "competitor_to_own"
    assert "窄柜" not in result.model_dump_json() and "X-item" not in result.model_dump_json()
    assert impact(snap, ImpactQuery(competitor="Y")).status == "unavailable"
    assert impact(snap, ImpactQuery(competitor="absent")).status == "unavailable"
    assert impact(snap, ImpactQuery(competitor="共用型-1", lookup="model")).status == "ambiguous"
    with pytest.raises(ValueError):
        impact(snap, ImpactQuery(competitor="X", view="rankings"))


def test_choice_only_real_sdk_and_scope(release):
    snap = bundle(release, ("AX",))

    async def run():
        async with client(application(snap, "fixture")) as session:
            tool, *_ = (await session.list_tools()).tools
            assert tool.name == TOOL.name
            reply = await session.call_tool(tool.name, {"competitor": "X型-1", "lookup": "model"})
            assert not reply.isError
            validate(reply.structuredContent, tool.outputSchema)
            assert reply.structuredContent["no_link_own"] == ["B"]
            assert "适用于窄柜" in reply.structuredContent["summary"]
            narrowed = await session.call_tool(tool.name, {"competitor": "X", "own_skus": ["A"], "view": "both"})
            assert narrowed.structuredContent["status"] == "partial"
            assert "B型-1" not in str(narrowed.structuredContent)
            denied = await session.call_tool(tool.name, {"competitor": "X", "own_skus": ["C"]})
            assert denied.isError and not denied.structuredContent
    asyncio.run(run())


def test_own_lookup_keeps_direction_ties_and_separate_coverage(release):
    config = json.loads(release.read_bytes())
    config["grant"]["competitors"] += ["D", "E"]
    save(release, config)
    snap = bundle(release, ranked=True)
    result = impact(snap, ImpactQuery(own="B", view="both", top_n=3))
    reverse = impact(snap, ImpactQuery(competitor="X", own_skus=["B"]))
    row, = result.choices.rows
    assert row.competitor.sku == "X"
    assert row.own_to_competitor == reverse.matches[0].own_to_competitor
    assert row.competitor_to_own == reverse.matches[0].competitor_to_own
    assert result.choices.mutual_count == 1
    assert result.choices.covered_competitors == 1 and result.competitor_count == 5
    assert result.status == "partial"
    ranked = impact(snap, ImpactQuery(own="A", view="rankings", top_n=2))
    assert [row.competitor.sku for row in ranked.rankings.rows] == ["D", "E"]
    for match in ranked.rankings.rows:
        assert match.own_to_competitor.pair.rank == match.own_to_competitor.pair.tied == 2
        assert match.competitor_to_own.status == "board_missing"
    below = impact(snap, ImpactQuery(own="A", view="rankings", top_n=1))
    assert not below.rankings.rows and below.rankings.own_to_competitor_status["outside_top_n"] == 3


def test_own_lookup_coverage_and_redaction(release):
    snap = bundle(release, ("XA",), members="AX", visible=False)
    result = impact(snap, ImpactQuery(own="A", view="both"))
    assert result.status == "partial" and result.rankings is None
    row, = result.choices.rows
    assert row.own_to_competitor is None and row.competitor_to_own.rationale is None
    assert row.competitor_to_own.anchor == "X" and row.competitor_to_own.peer == "A"
    assert "窄柜" not in result.model_dump_json() and "X-item" not in result.model_dump_json()
    uncovered = impact(snap, ImpactQuery(own="B"))
    assert uncovered.status == "unavailable" and not uncovered.choices.anchor_covered
    assert not uncovered.choices.rows
    assert impact(snap, ImpactQuery(own="X")).status == "unavailable"


def test_own_lookup_via_existing_mcp(release):
    snap = bundle(release, ("AX",))

    async def run():
        async with client(application(snap, "fixture")) as session:
            tool = (await session.list_tools()).tools[0]
            args = {"own": "A型-1", "lookup": "model"}
            validate(args, tool.inputSchema)
            reply = await session.call_tool(tool.name, args)
            assert not reply.isError, reply.content
            data = reply.structuredContent
            validate(data, tool.outputSchema)
            by_sku = await session.call_tool(tool.name, {"own": "A", "version": data["version"]})
            assert data == by_sku.structuredContent
            assert data["choices"]["rows"][0]["own_to_competitor"]["rationale"]["decision"]["task"] == "安装"
            assert "安装" in reply.content[0].text
            for invalid in (dict(own="A", competitor="X"), dict(own="A", own_skus=["B"]), dict(own="A", version="old")):
                bad = await session.call_tool(tool.name, invalid)
                assert bad.isError and not bad.structuredContent
    asyncio.run(run())


@pytest.mark.parametrize("fault", ["model", "period", "receipt", "cross", "duplicate"])
def test_bad_graph_rejected(release, fault):
    with pytest.raises(ValueError):
        bundle(release, ("AX", "AX") if fault == "duplicate" else ("AX",), fault=fault)
