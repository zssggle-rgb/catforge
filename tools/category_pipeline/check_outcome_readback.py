"""Read back the signed pack through the real expert adapters. No grants are expanded."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from catforge_gtm.category_pack import bind
from catforge_gtm.category_reports import _pair_context
from catforge_gtm.expert_dispatch import CategoryPair, dispatch
from catforge_gtm.public_contract import Pair
from catforge_gtm.public_experts import _analysis
from catforge_gtm.release import load_release

from expert_pack import verify
from intake import read, require
from run import digest, write_state


def verify_reads(snapshot, root, *, dispatch_all=False):
    pack = snapshot.category_pack
    grant = snapshot.catalog.grant
    allowed = grant.own | grant.competitors
    expected = {(s, t) for s in root["products"] if s in allowed
                for t in root["products"][s]["outgoing"] if t in allowed}
    require(set(pack.cards) == root["products"].keys() & allowed and expected == set(pack.differences),
            "授权范围或有向比较漏项")
    sources = {s: [v.model_dump(mode="json") for v in rows] for s, rows in pack.decision_sources.items()}
    directions = []
    counts = Counter()
    for s, t in sorted(expected):
        rows = [r.model_dump(mode="json") for r in pack.outcomes.get((s, t), ())]
        require(rows == root["outcomes"].get(s, {}).get(t, []), "结构化对照遗漏")
        directions.append([s, t, rows])
        _, lines = _pair_context(snapshot, s, t)
        prose = " ".join(body for _, body in lines)
        for row in rows:
            if not row["axis"] and row["match"] != "S":
                for sku, side in ((s, "left"), (t, "right")):
                    lookup = {v["evidence_id"]: v["value"] for v in sources[sku]}
                    require(all(lookup[r] in prose for r in row[side]), "双侧报告缺原文")
        if s in grant.own:
            counts["own_directions"] += 1
            if t in grant.competitors and dispatch_all:
                request = CategoryPair(own=s, competitor=t, category_code=snapshot.scope.category_code,
                    prompt="比较两款的主要购买理由和取舍", plan=True, with_evidence=True, compact=True,
                    view="competitive_comparison")
                resp = dispatch({snapshot.scope.category_code: snapshot}, request)
                record = resp.record["category"]
                require(resp.manager_report and record["edition"] == pack.edition and
                        (record["sku"], record["peer"]) == (s, t), "专家返回混版或换对手")
                counts["dispatch"] += 1
                public = _analysis(snapshot, Pair(own=s, competitor=t, category_code=snapshot.scope.category_code,
                                                  view="competitive_comparison", detail="full"))
                require(public.sections and public.sources and public.findings, "公开比较未返回完整报告")
                counts["public"] += 1
    process = subprocess.run(["node", str(Path(__file__).with_suffix(".mjs"))], check=True, text=True,
                             input=json.dumps(dict(products=sources, axes=pack.drivers, directions=directions),
                                              ensure_ascii=False), stdout=subprocess.PIPE, timeout=180)
    records = json.loads(process.stdout)
    require([(s, t) for s, t, *_ in records] == sorted(expected), "专家漏读")
    return dict(edition=pack.edition, sha256=pack.digest, profiles=len(pack.cards), own=len(grant.own),
                counts=dict(counts), rows=records)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pack", type=Path)
    p.add_argument("sha")
    p.add_argument("release", type=Path)
    p.add_argument("release_sha")
    p.add_argument("out", type=Path)
    p.add_argument("--dispatch-all", action="store_true")
    args = p.parse_args()
    require(not args.out.exists() and digest(args.release) == args.release_sha, "授权已变更或重复输出")
    receipt = verify(args.pack.parent, args.sha)
    root = read(args.pack.with_name("snapshot.json"), receipt["files"]["snapshot.json"])
    snapshot = bind(load_release(args.release), args.pack, args.sha)
    result = verify_reads(snapshot, root, dispatch_all=args.dispatch_all)
    snapshot.check_current()
    write_state(args.out, result)
    print(len(result["rows"]), result["counts"], digest(args.out))
