"""Offline QA only. Follow historical comparison leads across a rebuilt shortlist."""
import argparse
from collections import Counter
from pathlib import Path
from typing import TypedDict

import chain_inputs
import choice_links
import choice_review
import driver_basis
import driver_basis_check
import recompute_evidence
import role_emerging_check
import role_emerging_order
from choice_audit import replay
from intake import read, require
from role_evidence_order import seal
from run import digest


class Direction(TypedDict):
    sku: str
    peer: str
    rank: int | None
    current: str | None
    in_pool: bool
    strict: bool
    previous: list[str]
    retained: list[str]
    added: list[str]


def supported(pair):
    return {k for k, v in pair.get("choices", {}).items() if v["label"] in ("D", "P")}


def trace(old, new, peers) -> list[Direction]:
    """Track the directed pair, not the rank slot or the brand."""
    require(old["scope"] == new["scope"] == peers["scope"], "范围不一致")
    rows = []
    for s, items in old["comparisons"].items():
        current = peers["tracking"]["main"][s]
        for t, previous in items.items():
            keys = supported(previous)
            if not keys:
                continue
            require(previous["relation"]["rank"] == 1, "旧方向不是首位")
            rank = next((x["rank"] for x in current if x["sku"] == t), None)
            pair = new["comparisons"][s].get(t)
            require((pair["relation"]["rank"] if pair else None) == rank and
                    (s in peers["tracking"]["tracked_by"].get(t, [])) == bool(rank), "主榜反查不一致")
            now = supported(pair or {})
            strict = any(v["routes"] for v in (pair or {}).get("reasons", {}).values())
            require(not now or (rank == 1 and not strict), "已退出首位或已有严格路径仍在补查")
            rows.append(Direction(sku=s, peer=t, rank=rank, current=current[0]["sku"] if current else None,
                                  in_pool=any(v["sku"] == t for v in peers["peers"][s]), strict=strict,
                                  previous=sorted(keys), retained=sorted(keys & now), added=sorted(now - keys)))
    return rows


def _previous(source, path, sha, docs, needs):
    item = read(path, sha)
    require(item["source"] == source.pin and item["scope"] == source.scope and not item["publishable"]
            and item["needs"] == source.assets["needs"]["files"]["graph"], "历史范围或来源错误")
    for name, checksum in item["program"].items():
        require(digest(Path(__file__).with_name(name + ".py")) == checksum, "判读程序已变化")
    graph = read(path.with_name("graph.json"), item["files"]["graph"])
    votes = read(path.with_name("reviews.json"), item["files"]["reviews"])
    data = dict(ground=source.load("grounding"), facts=source.load("facts"), diff=source.load("differences"),
                pins=item["base"], docs=docs, needs=needs, choice_reviews=votes, scope=source.scope)
    require(driver_basis_check.verify(graph, data, sorted(docs)) == item["counts"], "历史补查未复现")
    return graph, votes, item["model"]


def checked_history(source, history, build, docs, needs):
    """Compare against a previously checked shortlist instead of the initial roster."""
    report, sha = history
    base, pin = build
    require(pin and sha, "缺少历史重算凭据")
    item = read(report, sha)
    record = read(base, pin)
    require(item["reconstructed"] == pin and item["source"] == record["source"] == source.pin
            and item["scope"] == record["scope"] == source.scope
            and item["publishable"] is False and record["publishable"] is False, "历史比较验收错版")
    graph = read(report.with_name("basis.json"), item["files"]["basis"])
    votes = read(report.with_name("reviews.json"), item["files"]["reviews"])
    refs = graph["source"]
    require(refs["reviews"] == item["files"]["reviews"] and refs["needs"] == source.assets["needs"]["files"]["graph"]
            and refs["diff"] == record["files"]["differences"]
            and refs["grounding"] == record["files"]["grounding"], "历史引用链不一致")

    def load(key):
        return read(base.with_name(key + ".json"), record["files"][key])

    data = dict(scope=source.scope, docs=docs, nodes=load("peers")["nodes"], facts=load("facts"),
                ground=load("grounding"), diff=load("differences"), pins=refs, needs=needs, choice_reviews=votes)
    require(driver_basis_check.verify(graph, data, sorted(docs)) == item["counts"], "上一版主竞品证据复验失败")
    return graph, votes


def run(source, rebuild, history, calls, out, previous_build=None, model=None):
    """Recheck both snapshots. No model request, no write to either input."""
    out.mkdir(exist_ok=False)
    path, sha = rebuild
    receipt = read(path, sha)
    require(receipt["source"] == source.pin and receipt["scope"] == source.scope
            and receipt["publishable"] is False and receipt["program"] == digest(Path(recompute_evidence.__file__))
            and receipt["checks"].keys() == recompute_evidence.LAYERS, "重算版本或范围不符")
    for layer, key in receipt["files"].items():
        require(digest(path.with_name(layer + ".json")) == key, "重算图层发生变化")

    def load(layer):
        return read(path.with_name(layer + ".json"), receipt["files"][layer])

    docs, needs = source.originals(), source.load("needs")
    keys = sorted(docs)
    if previous_build:
        require(model, "须明确比较判读缓存的模型版本")
        old, votes = checked_history(source, history, previous_build, docs, needs)
    else:
        old, votes, model = _previous(source, *history, docs, needs)
    peers, basis = load("peers"), load("basis")
    data = dict(scope=source.scope, docs=docs, nodes=peers["nodes"], facts=load("facts"),
                ground=load("grounding"), diff=load("differences"), pins=basis["source"])
    require(driver_basis_check.verify(basis, data, keys) == receipt["checks"]["basis"], "重算依据未复现")
    require(data["ground"]["source"]["needs"] == source.assets["needs"]["files"]["graph"], "需求标准错版")
    rows = choice_links.candidates(basis, docs, needs)
    # Keys bind scope, source hashes, direction, question and both complete witness sets.
    retained = {k: votes[k] for k in sorted(rows.keys() & votes.keys())}
    pending = {k: v for k, v in rows.items() if k not in retained}
    additional = choice_review.review(pending, replay(calls, model), needs)
    data.update(needs=needs, choice_reviews={**retained, **additional})
    files = dict(reviews=seal(out / "reviews.json", data["choice_reviews"]))
    data["pins"] = dict(data["pins"], reviews=files["reviews"], needs=source.assets["needs"]["files"]["graph"])
    graph = driver_basis.generate(data, keys)
    counts = driver_basis_check.verify(graph, data, keys)
    clean = {s: {t: {k: v for k, v in p.items() if k != "choices"} for t, p in items.items()}
             for s, items in graph["comparisons"].items()}
    require(dict(graph, comparisons=clean, source=basis["source"]) == basis, "补查影响了其他依据")
    files["basis"] = seal(out / "basis.json", graph)
    directions = trace(old, graph, peers)
    files["directions"] = seal(out / "directions.json", directions)
    del old, basis, data, clean

    plan = source.plan("chain")
    roster, weekly = chain_inputs.metrics(plan, source.scope, {s: d["identity"] for s, d in docs.items()})
    original = load("emerging")
    pins = original["source"]
    require(pins["basis"] == receipt["files"]["basis"] and pins["metrics"] == plan["metrics_sha256"]
            and pins["market_only"] == sorted(roster.keys() - docs.keys()) and pins["previous"] is None,
            "趋势来源或前期版本不符")
    inputs = dict(scope=source.scope, pins=dict(pins, basis=files["basis"]), market=plan["config"]["market"],
                  basis=graph, previous=None, policy=source.plan("emerging")["policy"], weekly=weekly)
    trend = role_emerging_order.build(inputs, keys)
    checked = role_emerging_check.verify(trend, inputs, keys)
    require(dict(trend, source=pins) == original and checked == receipt["checks"]["emerging"],
            "比较候选不应改变时间序列或新兴判断")
    files["emerging"] = seal(out / "emerging.json", trend)
    report = dict(scope=source.scope, source=source.pin, reconstructed=sha, previous=history[1],
                  program=digest(Path(__file__)), files=files, counts=dict(sorted(counts.items())),
                  emerging=dict(sorted(checked.items())),
                  matched=len(retained), pending=len(pending), replayed=len(additional), publishable=False,
                  previous_build=previous_build[1] if previous_build else None, model=model)
    print(seal(out / "audit.json", report), len(rows), len(retained), len(additional),
          Counter(row["rank"] for row in directions), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "rebuild", "history"):
        parser.add_argument("--" + key, nargs=2, required=True, metavar=("FILE", "SHA256"))
    parser.add_argument("--calls", type=Path, required=True)
    parser.add_argument("--previous-build", nargs=2, metavar=("FILE", "SHA256"))
    parser.add_argument("--model")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(recompute_evidence.Frozen(Path(args.source[0]), args.source[1]),
        (Path(args.rebuild[0]), args.rebuild[1]), (Path(args.history[0]), args.history[1]), args.calls, args.out,
        (Path(args.previous_build[0]), args.previous_build[1]) if args.previous_build else None, args.model)
