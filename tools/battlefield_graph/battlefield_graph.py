"""Build, publish, verify or query an approved category battlefield graph."""

import argparse
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

from battlefield_model import (FIELDS, MEMBERS, OTHER, PATHS, QUESTIONS, ROOT, SKUS, TABLES,
                               UPSTREAM, indexed, load_review, prepare, read, require)
from common import activate, options, projection_config, read_archive
from lookup import adjacent, pages
from publish import Brain, Target, canonical, connect_team, deliver, format_graph_code, literal, load_config


def check_sources(brain, client, category, opt, fact_config, graph, manifest):
    for key in (*UPSTREAM, "industry"):
        dep = manifest["upstream"][key]
        settings = read(opt[key + "_config"])
        scope = dict(category["scope"], scope_suffix="")
        settings["graph_code"] = format_graph_code(settings["graph_code"], scope)
        settings["graph_name"] = settings["graph_name"].format_map(scope)
        entry = SimpleNamespace(source=graph.source, root=dep["entry"])
        require(dep["manifest"]["graph"] == settings["graph_code"] and
                activate(brain, client, entry, projection_config(fact_config, settings), dep["manifest"], False)["is_current"],
                "引用的上游图已换版 " + key)


def read_members(brain, graph, audit, sku=None, code=None):
    require((sku is None or sku in audit["skus"]) and (code is None or code in audit["fields"]), "未知 SKU 或战场")
    by_sku = sku is not None
    ids = audit["skus"] if by_sku else audit["fields"]
    selected = [sku] if by_sku else ([code] if code is not None else ids)
    hits = adjacent(brain, graph, [graph.by_id[ids[k]] for k in selected], "out" if by_sku else "in")
    result = []
    for anchor, others in hits.items():
        for other, edge in others.items():
            for ev in edge["evidence"]:
                if ev["relation"] != "参与价值战场":
                    continue
                row = ev["detail"]
                pair = graph.by_id[audit["skus"][row["SKU"]]], graph.by_id[audit["fields"][row["战场编码"]]]
                require(pair == ((anchor, other) if by_sku else (other, anchor)), "成员端点与 SKU 或战场不符")
                if (not sku or row["SKU"] == sku) and (not code or row["战场编码"] == code):
                    result.append(row)
    return sorted(result, key=lambda r: (r["战场编码"], r["SKU"]))


def supporting_paths(brain, graph, audit, members):
    wanted = defaultdict(set)
    for member in members:
        for reason in member["购买问题"].split(" | "):
            qid, _ = reason.split(" ", 1)
            wanted[member["SKU"], qid].add(member["战场编码"])
    slugs = {k: graph.by_id[audit["questions"][canonical(k)]] for k in wanted}
    live = pages(brain, graph, slugs.values())
    result = []
    for key, slug in slugs.items():
        for row in live[slug]["data"]["paths"]:
            codes = sorted(wanted[key].intersection(row["战场编码"].split(" | ")))
            if codes:
                result.append(dict(fields=codes, question_page=slug, detail=row))
    return result


def verify_edges(brain, graph):
    """Two indexed joins on the release tag; compare every endpoint, type and full evidence hash."""
    expected = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in graph.links.items()}
    counts = {}
    for direction, anchor, peer in (("out", "from_page_id", "to_page_id"), ("in", "to_page_id", "from_page_id")):
        sql = ("select json_build_array(a.slug,b.slug,l.link_type,encode(sha256(convert_to(l.context,'UTF8')),'hex')) "
               f"from pages a join links l on l.{anchor}=a.id join pages b on b.id=l.{peer} "
               f"where l.link_source={literal(graph.tag)} and a.source_id={literal(graph.source)} "
               "and b.source_id=a.source_id and a.deleted_at is null and b.deleted_at is null")
        remaining = dict(expected)
        for line in brain.sql(sql).splitlines():
            a, b, kind, digest = json.loads(line)
            key = (a, b, kind) if direction == "out" else (b, a, kind)
            require(remaining.pop(key, None) == digest, "关系端点、类型或证据回读不符 " + direction)
        require(not remaining, "回读缺少关系 " + direction)
        counts[direction] = len(expected)
    return counts


def reconcile(brain, graph, audit, rows):
    live_members = read_members(brain, graph, audit)
    require(indexed(live_members, "SKU", "战场编码") == indexed(rows[MEMBERS], "SKU", "战场编码"), "回读成员明细不符")
    field_pages = pages(brain, graph, [graph.by_id[v] for v in audit["fields"].values()])
    for row in rows[FIELDS]:
        require(field_pages[graph.by_id[audit["fields"][row["战场编码"]]]]["data"]["detail"] == row, "战场定义回读不符")
    details = defaultdict(list)
    for r in rows[PATHS]:
        details[r["SKU"], r["问题编号"]].append(r)
    live = pages(brain, graph, [graph.by_id[v] for v in audit["questions"].values()])
    for r in rows[QUESTIONS]:
        key = (r["SKU"], r["问题编号"])
        page = live[graph.by_id[audit["questions"][canonical(key)]]]["data"]
        require(page["detail"] == r and page["paths"] == details[key], "逐题角色、依据或条件回读不符 " + str(key))
    directions = verify_edges(brain, graph)
    return dict(directions=directions, differences=0, skus=len(rows[SKUS]), memberships=len(live_members),
                markets=len(audit["markets"]), fields=len(field_pages), questions=len(live), evidence_rows=len(rows[PATHS]))


def execute(action, config, bindings, package=None, sku=None, code=None):
    require(action in ("build", "publish", "verify", "query"), "未知操作")
    category, opt = options(config, bindings, "battlefield_graph")
    fc = load_config(ROOT / category["fact_config"])[0]
    cfg = projection_config(fc, opt)
    result = read_archive(category["scope"], opt, cfg, package) if package else prepare(category, opt)
    _, _, manifest, graph, directory = result
    require(manifest["version"] == opt["edition"] and manifest["review_status"] == "approved" and
            manifest["approved_review_sha256"] == opt["approved_review_sha256"], "归档与获批版本不符")
    if action == "build":
        return dict(package=str(directory), **manifest)
    audit = read(directory / "review.json")
    # A low degree owned endpoint keeps the independent native MCP backlink probe bounded.
    degrees = Counter(b for _, b, _ in graph.links)
    choices = ((a, b) for a, b, _ in graph.links if a in graph.pages and b in graph.pages)
    graph.example = min(choices, key=lambda e: (degrees[e[1]], e))

    def before(brain, client):
        check_sources(brain, client, category, opt, fc, graph, manifest)

    def after(brain, client, p):
        extra = {}
        if action == "verify":
            _, rows = load_review(opt["review"], opt["approved_review_sha256"], TABLES, OTHER)
            extra = reconcile(brain, p, audit, rows)
        if action == "query":
            extra["members"] = read_members(brain, p, audit, sku, code)
            extra["supporting_paths"] = supporting_paths(brain, p, audit, extra["members"])
        state = activate(brain, client, p, cfg, manifest, action == "publish")
        require(state["is_current"], "价值战场不是当前版本")
        return dict(state, **extra)

    if action == "query":
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name == cfg["publish"]["expected_target_name"]
                and target.source == graph.source, "查询目标或来源不符")
        brain = Brain(target)
        require(brain.preflight()["action"] == "reuse", "目标脑未就绪")
        client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, target.source)
        before(brain, client)
        return dict(after(brain, client, graph), brain_id=target.expected_brain_id)

    receipt = deliver("publish" if action == "publish" else "verify", cfg, manifest, graph, opt.get("target"), after,
                      before_verify=before)
    return dict(receipt, package=str(directory))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "publish", "verify", "query"))
    for arg in ("config", "bindings", "package"):
        parser.add_argument("--" + arg, type=Path, required=arg != "package")
    parser.add_argument("--sku")
    parser.add_argument("--code")
    try:
        print(canonical(execute(**vars(parser.parse_args()))))
    except (KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
        parser.exit(1, str(exc) + "\n")
