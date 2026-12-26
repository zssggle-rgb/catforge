"""Read both QA snapshots with the production Python reader, without registering a pack."""
import argparse
import json
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from intake import read, require
from run import digest, fingerprint
from weekly_inputs import pinned


def exercise(snap, graph, tracking, sku, peer):
    from catforge_gtm.expert_dispatch import (
        CategoryImpact, CategoryPair, CategoryPerformance, CategoryProfile, dispatch,
    )
    from catforge_gtm.market_size import read_market_study, SizingFilter, channel_sizes

    pack = snap.category_pack
    grant = snap.catalog.grant
    allowed = grant.own | grant.competitors
    require(sku in grant.own and peer in grant.competitors, "抽查对象不在授权角色内")
    require(pack.edition == graph["edition"] and list(pack.weeks) == tracking["weeks"]
            and pack.cards.keys() == allowed & graph["products"].keys()
            and not pack.cards.keys() & set(graph["coverage"]["market_only"]), "专家投影范围错误")
    pairs = {(s, row["sku"]): row["rank"] for s in pack.cards for row in tracking["main"][s]
             if row["sku"] in pack.cards}
    require(pairs == {k: r.rank for k, r in snap.rankings.pairs.items()}, "读回主榜漏项或名次错误")
    study = read_market_study(snap, SizingFilter(weeks=4))
    require({m.sku for m in study.market_map.members} == allowed, "市场分母与授权不符")
    sizes = channel_sizes(study, study.market_map.members)
    market = {v.channel: [str(v.current.units), str(v.current.revenue)] for v in sizes}
    options = dict(compact=True, category_code=snap.scope.category_code)
    queries = [
        ("BA-05", CategoryPerformance(**options, own=sku)),
        ("CR-05", CategoryImpact(**options, own=sku, view="both", prompt="这款产品的主要竞品有哪些？")),
        ("CR-05", CategoryImpact(**options, competitor=peer, view="both", prompt="这款竞品影响哪些我品？")),
        ("CR-06", CategoryPair(**options, own=sku, competitor=peer, prompt="这两款产品有什么差异？")),
        ("PR-05", CategoryProfile(**options, sku=sku, prompt="这款产品的核心卖点有哪些？")),
    ]
    answers = []
    for name, request in queries:
        answer = dispatch({snap.scope.category_code: snap}, request)
        record = answer.original if name == "BA-05" else answer
        require(answer.question_id == name and record.version == snap.version, "专家问题或版本错配")
        answers.append([name, fingerprint(record.model_dump(mode="json"))])
    snap.check_current()
    return dict(edition=pack.edition, weeks=list(pack.weeks), sales=list(study.windows.current),
                cards=len(pack.cards), ranks=len(pairs), sample_rank=pairs.get((sku, peer)),
                answers=answers, market=market, members=len(study.market_map.members))


def inspect(plan, proof, controls, sku, peer):
    from catforge_gtm.category_pack import bind, LAYERS
    from catforge_gtm.release import load_release

    code = plan["category_code"]
    path, checksum = proof
    result = read(path, checksum)
    require(checksum and result["schema"] == "weekly-comparison-qa-v1" and not result["differences"]
            and not result["publishable"] and result["plan"] == fingerprint(plan), "未通过同截止对照")
    release = plan["categories"][code]["release"]
    pinned(release)
    base = load_release(Path(release["path"]))
    entry, = [v for v in pinned(plan["registry"])["entries"] if v["category_code"] == code]
    pack = entry["pack"]
    active = Path(pack["path"])
    require(not entry.get("review"), "需额外复核包")
    old = bind(base, active, pack["sha256"])
    before = exercise(old, read(active.with_name("snapshot.json")),
                      read(active.with_name("peers.json"))["tracking"], sku, peer)
    after = []
    for mode, folder in zip(("incremental", "full"), controls, strict=True):
        receipt = read(folder / "receipt.json", result[mode])
        require(receipt["mode"] == mode and receipt["plan"] == result["plan"], "验收回执错配")
        snapshot = path.parent / mode / "snapshot.json"
        graph = read(snapshot)
        require(fingerprint(graph) == result["verified"]["snapshot"], "验收后整图变化")
        with tempfile.TemporaryDirectory(dir=path.parent) as name:
            tmp = Path(name)
            files = {}
            for layer in sorted(LAYERS):
                filename = layer + ".json"
                if layer == "snapshot":
                    src, expected = snapshot, digest(snapshot)
                elif layer in {"values", "claims", "needs", "comparison"}:
                    src, expected = active.with_name(filename), pinned(pack)["files"][filename]
                else:
                    src, expected = folder / filename, receipt["files"][filename]
                require(not src.is_symlink(), "拒绝链接文件")
                shutil.copyfile(src, tmp / filename)
                require(digest(tmp / filename) == expected, "读回图层变化")
                files[filename] = expected
            # No registry, acceptance claim or factory release manifest.
            binding = tmp / "qa-only.json"
            binding.write_text(json.dumps(dict(schema="category-expert-v1", publishable=False,
                category_code=code, project_id=entry["project_id"], version=graph["scope"]["version"],
                files=files, edition=graph["edition"]), sort_keys=True))
            snap = bind(base, binding, digest(binding))
            after.append(exercise(snap, graph, read(tmp / "peers.json")["tracking"], sku, peer))
    require(after[0] == after[1], "同版离线读回不一致")
    target = after[0]
    recent = result["changes"]["totals"]["recent"]["reported"]
    require(target["weeks"][-4:] == target["sales"] == result["changes"]["periods"]["recent"]
            and all(sum(Decimal(row[i]) for row in target["market"].values()) == Decimal(recent[k])
                    for i, k in enumerate(("units", "amount"))), "市场范围或读回量额不一致")
    old.check_current()
    return dict(before=before, after=target, comparison=checksum, publishable=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("comparison", type=Path)
    parser.add_argument("proof")
    parser.add_argument("incremental", type=Path)
    parser.add_argument("full", type=Path)
    parser.add_argument("sku")
    parser.add_argument("peer")
    args = parser.parse_args()
    print(json.dumps(inspect(read(args.plan, args.sha256), (args.comparison, args.proof),
                            (args.incremental, args.full), args.sku, args.peer), ensure_ascii=False))
