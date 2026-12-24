"""Publish tie-inclusive, directional SKU rankings to an existing CatForge brain."""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from decimal import DecimalException
from pathlib import Path

from ranking import inputs, require, select

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/common_claim_graph"))
from common import Facts, Graph, activate, freeze_graph, options, projection_config, read, read_archive
from lookup import adjacent
from publish import Brain, Target, canonical, connect_team, deliver, hash_of, load_config, load_package

COMPETITOR = "入选本款竞品榜"


def source_rows(category, opt):
    summary, overview, ranking, hashes = inputs(opt["review"])
    require(hash_of(hashes) == opt["approved_review_sha256"], "榜单输入摘要与指定版本不符")
    require(all(summary[k] == category["scope"][k] for k in ("category_code", "project_id"))
            and summary["brand"] == opt["brand"], "榜单属于其他项目、品类或品牌")
    selected = select(summary, overview, ranking, opt["top_n"])
    if "coverage_rechecks" in summary:
        require(opt["top_n"] == 10, "全池发布须按已复核的前十含并列")
        reviewed = read(opt["review"] / "发布前复核.json")
        decisions = (opt["review"] / "购买理由复核.json").read_bytes()
        require(reviewed["status"] == "passed" and reviewed["source_hashes"] == hashes
                and not reviewed.get("offer_unit_pending") and not reviewed.get("measurement_pending")
                and reviewed.get("business_sha256") == hashlib.sha256(decisions).hexdigest(),
                "机型池全榜缺少对应版本的业务验收")
        expected = {(sku, peer["detail"]["候选SKU"]) for sku, rows in selected.items() for peer in rows}
        checks = [(key.split("/")[1], peer, item["status"]) for key, group in json.loads(decisions).items()
                  for peer, item in group.items()]
        require(len(checks) == len(expected) and {(a,b) for a,b,status in checks if status=="pass"} == expected,
                "机型池业务验收未逐对通过")
    return summary, overview, selected, hashes


def prepare(category, opt, source):
    summary, overview, selected, hashes = source
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    require(fm["batch_key"] == summary["snapshot"] and fm["output_sha256"]["nodes"] == summary["input_hashes"]["fact_nodes"],
            "竞品榜与 SKU 事实快照不符")
    scope = {k: summary[k] for k in ("project_id", "category_code", "snapshot", "period", "brand")}
    facts = Facts(fc, fm, nodes)
    brand_skus = {sku for sku, node in facts.skus.items()
                 if (node["data"].get("registered_brand") or {}).get("brand_name") == summary["brand"]}
    scope_hash = summary["input_hashes"].get("excel_scope")
    if scope_hash or "excel_scope" in opt:
        require(scope_hash and "excel_scope" in opt, "必须为评分与发布绑定同一份 Excel 名单")
        raw = opt["excel_scope"].read_bytes()
        require(hashlib.sha256(raw).hexdigest() == scope_hash, "竞品榜与 Excel 名单版本不符")
        workbook = json.loads(raw)
        home, pool = set(workbook["anchors"]), set(workbook["candidates"])
        require(not home & pool and home | pool == facts.skus.keys(), "Excel 名单与发布事实不一致")
        require({p["detail"]["候选SKU"] for items in selected.values() for p in items} <= pool, "榜单含机型池外候选")
        brand_skus &= home
        if "coverage_rechecks" in summary:
            excluded = set(workbook["excluded"])
            require(excluded <= home and hash_of(sorted(facts.skus.keys() - excluded)) == workbook["pool_sha256"],
                    "发布机型池排除范围变化")
            brand_skus -= excluded
            require(brand_skus == set(workbook["eligible_anchors"]), "机型池品牌名单不符")
    require(brand_skus == set(selected), "本品榜未覆盖事实快照的完整品牌名单")
    g = Graph(scope, opt["graph_name"], facts, opt["edition"], relation_name="SKU竞品榜关联")
    anchors, ids, lists = {}, {}, {}
    for row in overview:
        sku, model = row["本品SKU"], row["本品型号"]
        peers = selected[sku]
        anchors[sku] = ids[sku] = facts.sku(sku, model, summary["brand"])
        counts = dict(accepted=int(row["认定"]), published=len(peers), top_n=opt["top_n"])
        lists[sku] = g.node("competitor_list", [sku], model + " · 竞品榜",
                            dict(sku=sku, model=model, **counts, scope=scope, algorithm=summary["version"]))
        g.link(g.root, "收录竞品榜", lists[sku], dict(sku=sku))
        g.link(anchors[sku], "有竞品榜", lists[sku], counts)
        for item in peers:
            detail = item["detail"]
            peer = detail["候选SKU"]
            ids[peer] = facts.sku(peer, detail["候选型号"], detail["候选品牌"])
            g.link(anchors[sku], COMPETITOR, ids[peer], dict(**item, period=summary["period"],
                   algorithm=summary["version"], review_status=summary["review_status"]))
    sizes = [len(peers) for peers in selected.values()]
    counts = dict(anchors=len(sizes), pairs=sum(sizes), accepted=sum(int(r["认定"]) for r in overview),
                  peers=len({i["detail"]["候选SKU"] for items in selected.values() for i in items}),
                  size_distribution=dict(sorted(Counter(sizes).items())))
    audit = dict(anchors=anchors, skus=ids, lists=lists)
    return freeze_graph(g, opt, fc, opt["edition"], audit, dict(counts=counts, top_n=opt["top_n"],
        previous=opt.get("previous"), review_status=summary["review_status"], algorithm=summary["version"],
        approved_review_sha256=opt["approved_review_sha256"], source_sha256=hashes, fact_manifest_hash=hash_of(fm)))


def read_peers(brain, graph, audit, codes, direction):
    slugs = [graph.by_id[audit["skus"][s]] for s in codes]
    result = []
    for anchor, edges in adjacent(brain, graph, slugs, direction).items():
        for peer, edge in edges.items():
            for item in edge["evidence"]:
                if item["relation"] == COMPETITOR:
                    row = item["detail"]
                    endpoints = tuple(graph.by_id[audit["skus"][row[k]]] for k in ("本品SKU", "候选SKU"))
                    require(endpoints == ((anchor, peer) if direction == "out" else (peer, anchor)), "竞品方向或型号不符")
                    result.append({k: item[k] for k in ("rank", "tied", "detail")})
    return sorted(result, key=lambda i: (i["detail"]["本品SKU"], i["rank"], i["detail"]["候选SKU"]))


def reconcile(brain, graph, audit, selected):
    expected = [row for sku in sorted(selected) for row in selected[sku]]
    peers = {r["detail"]["候选SKU"] for r in expected}
    require(set(selected) == audit["anchors"].keys(), "归档本品名单不符")
    checks = {}
    for direction, codes in (("out", selected), ("in", peers)):
        live = read_peers(brain, graph, audit, codes, direction)
        require(live == expected, "竞品、原榜名次、并列数或完整原文回读不符 " + direction)
        checks[direction] = len(live)
    return dict(verified_anchors=len(selected), verified_peers=len(peers), directions=checks)


def execute(action, config, bindings, package=None, sku=None, reverse=False):
    require(action in ("build", "publish", "verify", "query"), "未知操作")
    require((action == "query") == bool(sku) and (not reverse or sku), "按 SKU 查询时请指定 query 和 --sku")
    category, opt = options(config, bindings, "competitor_graph")
    fc = load_config(ROOT / category["fact_config"])[0]
    cfg = projection_config(fc, opt)
    source = source_rows(category, opt) if not package or action != "query" else None
    if package:
        _, _, m, graph, directory = read_archive(category["scope"], opt, cfg, package)
        if source:
            summary, _, _, hashes = source
            require(m["source_sha256"] == hashes and m["algorithm"] == summary["version"] and
                    all(m["scope"][key] == summary[key] for key in ("snapshot", "brand", "period")) and
                    m["review_status"] == summary["review_status"], "归档的来源、算法或期间与全榜不符")
    else:
        _, _, m, graph, directory = prepare(category, opt, source)
    require(m["version"] == opt["edition"] and m["top_n"] == opt["top_n"] and
            m["scope"]["brand"] == opt["brand"] and m["approved_review_sha256"] == opt["approved_review_sha256"],
            "归档与所选竞品榜版本不符")
    if action == "build":
        return dict(package=str(directory), **m)
    audit = read(directory / "review.json")
    graph.example = [graph.root, graph.by_id[next(iter(audit["lists"].values()))]]
    if action == "query":
        require(sku in audit["skus"], "该 SKU 未出现在本版竞品榜")
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name == cfg["publish"]["expected_target_name"]
                and target.source == graph.source, "查询目标或来源不符")
        brain = Brain(target)
        require(brain.preflight()["action"] == "reuse", "目标脑未就绪")
        client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, graph.source)
        state = activate(brain, client, graph, cfg, m, False)
        require(state["is_current"], "请求的榜单不是当前版本")
        return dict(state, sku=sku, results=read_peers(brain, graph, audit, [sku], "in" if reverse else "out"))

    def verified(brain, client, projection):
        checks = reconcile(brain, projection, audit, source[2])
        state = activate(brain, client, projection, cfg, m, action == "publish")
        require(state["is_current"], "榜单不是当前版本")
        return dict(state, **checks)

    receipt = deliver(action, cfg, m, graph, opt.get("target"), verified)
    return dict(receipt, package=str(directory))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "publish", "verify", "query"))
    for key in ("config", "bindings", "package"):
        parser.add_argument("--" + key, type=Path, required=key != "package")
    parser.add_argument("--sku")
    parser.add_argument("--reverse", action="store_true")
    try:
        print(canonical(execute(**vars(parser.parse_args()))))
    except (ValueError, KeyError, RuntimeError, DecimalException, OSError) as exc:
        parser.exit(1, str(exc) + "\n")
