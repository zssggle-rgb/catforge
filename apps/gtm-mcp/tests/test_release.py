import asyncio
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os

import pytest

import competitor_graph as cg
from conftest import CONFIG
from ranking import inputs

from catforge_gtm.cli import TOOL, application
from catforge_gtm.release import load_release
from test_transport import client


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False))


def write_table(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def release(tmp_path, scope, grant):
    directory = tmp_path / "review"
    directory.mkdir()
    facts = cg.read(tmp_path / "facts" / "manifest.json")
    summary = dict(project_id=scope.project_id, category_code=scope.category_code, period=scope.period,
                   snapshot=scope.snapshot, brand="A", version=scope.algorithm, anchors=1, candidates=6,
                   statuses={"认定": 4, "排除": 1, "待核": 1}, excluded_brand_group=["A"],
                   review_status="旧版固定文案", input_hashes={"fact_nodes": facts["output_sha256"]["nodes"]})
    save(directory / "运行摘要.json", summary)
    write_table(directory / "本品汇总.csv", [dict(本品SKU="A", 本品型号="A型-1", 候选=6, 认定=4, 待核=1, 排除=1)])
    rows = [dict(本品SKU="A", 本品型号="A型-1", 候选SKU=peer, 候选品牌=peer,
                 候选型号=("共用" if peer in "YZ" else peer) + "型-1", 结论=status, 名次=rank, 综合分=score,
                 认定或未认定原因="安装条件", 本品直接依据="A 的引文", 候选直接依据=peer + " 的引文",
                 本品价值主张="薄嵌", 逐题已证取舍="齐平嵌入", 价格比较="跳过")
            for peer, rank, score, status in [("C", 1, 92, "认定"), ("D", 2, 80, "认定"),
                                              ("E", 2, 80, "认定"), ("X", 4, 71, "认定"),
                                              ("Y", "", "", "待核"), ("Z", "", "", "排除")]]
    write_table(directory / "逐款竞品全榜.csv", rows[:4])
    pairs = directory / "逐对候选核验.csv"
    write_table(pairs, rows)
    category = dict(project_id=scope.project_id, category_code=scope.category_code, category_name="冰箱")
    save(tmp_path / "category.json", dict(scope=category, fact_config=str(CONFIG)))
    save(tmp_path / "profile.json", dict(category, category_research_config=str(tmp_path / "category.json"),
                                         competitor_graph=str(cg.ROOT / "configs/sku-profile/competitor-graph.json")))
    save(tmp_path / "binding.json", dict(brand="A", edition="test", top_n=2, review="review", facts="facts",
                                         packages="packages", target="test",
                                         approved_review_sha256=cg.hash_of(inputs(directory)[3])))
    built = cg.execute("build", tmp_path / "profile.json", tmp_path / "binding.json")
    package = built.pop("package")
    digest = cg.hash_of(built)
    receipt = dict(status="verified", brain_id=scope.instance, source=scope.source_id,
                   pages_missing_before=0, links_missing_before=0)
    save(tmp_path / "facts-verify.json", dict(receipt, manifest_sha256=scope.fact_manifest_hash))
    save(tmp_path / "board-verify.json", dict(receipt, manifest_sha256=digest, is_current=True, entry="test"))
    save(tmp_path / "current.json", dict(graph=built["graph"], batch=built["batch_key"], entry="test",
                                         version=built["version"], manifest_sha256=digest))
    board = dict(brand="A", graph=built["graph"], package=package, current="current.json", manifest_sha256=digest,
                 verify="board-verify.json",
                 audit=dict(directory="review", pairs_sha256=hashlib.sha256(pairs.read_bytes()).hexdigest()))
    file = tmp_path / "release.json"
    save(file, dict(scope=scope.model_dump(), grant=grant.model_dump(mode="json"), facts="facts",
                    facts_verify="facts-verify.json", rankings=[board]))
    return file


def test_hot_snapshot_checks_avoid_rereading_and_detect_replacements(release, monkeypatch):
    snapshot = load_release(release)
    path = release.parent / "current.json"
    original = path.read_bytes()
    stamp = path.stat()
    with monkeypatch.context() as patch:
        patch.setattr(type(path), "open", lambda *args: pytest.fail("unchanged snapshot reopened"))
        snapshot.check_current()
    temp = path.with_suffix(".new")
    temp.write_bytes(original)
    temp.replace(path)
    snapshot.check_current()
    path.write_bytes(b" " * len(original))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with pytest.raises(ValueError, match="入口已切换"):
        snapshot.check_current()
    path.unlink()
    with pytest.raises(ValueError, match="入口已切换"):
        snapshot.check_current()


@pytest.mark.parametrize("readers", [1, 10, 30])
def test_concurrent_snapshot_and_rank_reads(release, readers):
    snapshot = load_release(release)

    def lookup(index):
        snapshot.check_current()
        if index % 4 == 0:
            with pytest.raises(PermissionError):
                snapshot.rankings.direction("A", "C", 10)
        else:
            assert snapshot.rankings.direction("A", "X", 10).pair.rank == 4
            assert snapshot.rankings.direction("X", "A", 10).status == "board_missing"
        snapshot.check_current()
        return 1

    with ThreadPoolExecutor(max_workers=readers) as pool:
        assert sum(pool.map(lookup, range(1000))) == 1000


def test_real_factory_archives(release):
    rankings = load_release(release).rankings
    assert rankings.direction("A", "X", 2).status == "outside_top_n"
    match = rankings.direction("A", "X", 10)
    assert match.status == "truncated" and match.pair.rank == 4
    assert match.pair.evidence.anchor_claim == "薄嵌" and not match.pair.evidence.reasons
    assert rankings.direction("A", "Y", 10).status == "pending"
    assert rankings.direction("A", "Z", 10).status == "excluded"
    assert rankings.direction("X", "A", 10).status == "board_missing"
    with pytest.raises(PermissionError):
        rankings.direction("A", "C", 10)
    data = cg.read(release)
    data["rankings"][0].pop("audit")
    data["grant"]["competitors"] += ["D", "E"]
    save(release, data)
    graph = load_release(release).rankings
    assert graph.direction("A", "X", 10).status == "truncated"
    assert graph.direction("A", "X", 2).status == "not_listed"
    assert graph.direction("A", "Y", 2).status == "not_listed"
    for peer in "DE":
        hit = graph.direction("A", peer, 2)
        assert hit.status == "matched" and hit.pair.rank == hit.pair.tied == 2


def test_release_to_mcp_and_current_change(release):
    data = cg.read(release)
    data["grant"]["competitors"].append("D")
    save(release, data)

    async def run():
        async with client(application(load_release(release), "fixture")) as session:
            hit = await session.call_tool(TOOL.name, {"competitor": "D"})
            result = hit.structuredContent
            assert result["source"] == "published" and result["coverage"]["distinct_hits"] == 1
            assert result["comparisons"][0]["own_to_competitor"]["pair"]["tied"] == 2
            assert "旧版固定文案" not in str(result) and "C 的引文" not in str(result)
            assert not result["first_compare"] and not result["needs_calculation"]
            ambiguous = await session.call_tool(TOOL.name, {"competitor": "共用型-1", "lookup": "model"})
            assert ambiguous.structuredContent["status"] == "ambiguous"
            cut = await session.call_tool(TOOL.name, {"competitor": "X"})
            assert cut.structuredContent["coverage"]["distinct_hits"] == 0
            save(release.parent / "current.json", {})
            stale = await session.call_tool(TOOL.name, {"competitor": "D"})
            assert stale.isError and not stale.structuredContent

    asyncio.run(run())


@pytest.mark.parametrize("change", [
    "version", "current", "tampered", "mismatch", "duplicate", "scope", "instance", "source_id", "replaced",
])
def test_fail_closed(release, change):
    snapshot = load_release(release)
    data = cg.read(release)
    binding = data["rankings"][0]
    if change == "current":
        save(release.parent / "current.json", {"manifest_sha256": "stale"})
        with pytest.raises(ValueError):
            snapshot.check_current()
    elif change in ("instance", "source_id"):
        data["scope"][change] = "unexpected"
    elif change == "replaced":
        path = release.parent / binding["verify"]
        save(path, dict(cg.read(path), is_current=False))
    elif change == "version":
        data["scope"]["period"] = "other"
    elif change == "scope":
        binding["audit"]["pools"] = {"A": ["X"]}
    else:
        pairs = release.parent / "review" / "逐对候选核验.csv"
        with pairs.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if change == "duplicate":
            rows[-1].update(候选SKU="Y", 候选品牌="Y")
        else:
            rows[0]["本品直接依据"] = "变更"
        write_table(pairs, rows)
        if change != "tampered":
            binding["audit"]["pairs_sha256"] = hashlib.sha256(pairs.read_bytes()).hexdigest()
    save(release, data)
    with pytest.raises(ValueError):
        load_release(release)
