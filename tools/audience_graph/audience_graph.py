"""Publish approved target audiences against an existing category fact and selling-point graph."""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/common_claim_graph"))
from common import Facts, Graph, activate, dependency, freeze_graph, load_review, options, projection_config, read, read_archive, require
from lookup import adjacent, check_directions, pages
from publish import Brain, Target, canonical, connect_team, deliver, format_graph_code, hash_of, load_config, load_package

TABLE, MEMBERS, PATHS, ROSTER = "通用客群候选.csv", "逐款客群归属.csv", "直接支撑卖点.csv", "按款查询.csv"
OTHERS = ("解析客群处置.csv", "客群与全部型号卖点.md")
HAS, RAW, SUPPORT = "面向目标客群", "厂家原文定位客群", "直接支撑客群购买理由"


def raw_refs(facts, row):
    sku = row["SKU"]
    ids = row["客群原文依据"].split(" | ")
    texts = row["厂家客群原文"].split(" ｜ ") if len(ids) > 1 else [row["厂家客群原文"]]
    require(len(ids) == len(texts) and len(set(ids)) == len(ids), "厂家定位来源数不符")
    result = []
    for evidence_id, quote in zip(ids, texts):
        table, rid, slot = evidence_id.rsplit(":", 2)
        n = facts.statements[sku][int(rid), int(slot)]
        data = n["data"]
        require(n["kind"] == "audience_text" and data["model_code"] == sku and quote and
                table in (data["source_table"], data["source_table"].rsplit(".", 1)[-1]) and
                quote in (data["title"], data["description"]), "厂家客群原文与事实页不符 " + sku)
        result.append((facts.ref(n["id"]), evidence_id, quote))
    return result


def parsed_index(archive, scope, fact_hash, review):
    _, _, manifest, p, directory = archive
    require(manifest["scope"] == scope and manifest["publication"] == "category" and
            manifest["fact_manifest_hash"] == fact_hash, "解析图与事实范围不符")
    skus = read(directory / "review.json")["skus"]
    require(hash_of([[sku, skus[sku]["result_sha256"]] for sku in sorted(skus)]) == review["source_sha256"],
            "客群与卖点使用的逐款解析版本不符")
    quotes = {}
    with (directory / "edges.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            e = json.loads(line)
            for ev in e["evidence"]:
                if ev["relation"] == "提炼自":
                    quotes[e["from"], ev["ref"], ev["excerpt"]] = ev["evidence_id"]
    result = {}
    with (directory / "nodes.jsonl").open(encoding="utf8") as stream:
        for line in stream:
            n = json.loads(line)
            if n["kind"] != "sku_parsed_selling_point":
                continue
            d, uid = n["data"], n["id"]
            sku, sid = d["sku"], d["id"]
            require(skus[sku]["items"][sid] == uid and d["result_sha256"] == skus[sku]["result_sha256"],
                    "解析项身份不符")
            source = []
            for ev in d["evidence"]:
                ref, excerpt = ev["ref"], ev["excerpt"]
                source.append(f"{ref}〔{quotes[uid, ref, excerpt]}〕{excerpt}")
            slug = p.by_id[uid]
            result[sku, sid] = (uid, d["name"], " ｜ ".join(source), (uid, slug, p.proofs[slug]))
    return skus, result


def attach(g, review, rows, skus, points):
    facts = g.facts
    by_sku = {r["SKU"]: r for r in rows[ROSTER]}
    require(len(by_sku) == len(rows[ROSTER]) == review["skus"] and by_sku.keys() == skus.keys() == facts.skus.keys(),
            "型号范围与事实或解析图不符")
    sku_ids = {sku: facts.sku(sku, r["型号"]) for sku, r in by_sku.items()}
    require(all(skus[s]["sku_node"] == uid for s, uid in sku_ids.items()), "解析图的 SKU 身份不符")
    groups = {r["编码"]: r for r in rows[TABLE]}
    require(0 < len(groups) == len(rows[TABLE]) == review["groups"] <= 20, "客群定义数不符")
    ids = {}
    for code, row in groups.items():
        require(all(row[k].strip() for k in ("编码", "通用客群", "定义", "易混边界")), "客群定义缺失")
        uid = g.node("common_audience", [code], row["通用客群"], dict(code=code, name=row["通用客群"],
                     definition=row["定义"], boundary=row["易混边界"], review_status="approved"))
        g.link(facts.ref(facts.category), "有通用客群", uid, {"code": code})
        g.link(g.root, "收录通用客群", uid, {"code": code})
        ids[code] = uid

    members, origins, linked_points = {}, defaultdict(dict), defaultdict(dict)
    for row in rows[MEMBERS]:
        sku, code, aid = key = (row["SKU"], row["客群编码"], row["解析客群编号"])
        require(key not in members and aid and row["本款解析客群"] and row["通用客群"] == groups[code]["通用客群"]
                and all(row[k] == by_sku[sku][k] for k in ("型号", "品牌")), "客群归属身份不符")
        members[key] = row
        evidence = dict(sku=sku, code=code, audience_id=aid, audience=row["本款解析客群"])
        refs = raw_refs(facts, row)
        g.link(sku_ids[sku], HAS, ids[code], dict(evidence, source_ids=[n for n, _, _ in refs]))
        for uid, eid, quote in refs:
            origins[sku][eid] = uid
            g.link(uid, RAW, ids[code], dict(evidence, evidence_id=eid, quote=quote))

    seen, supports, per_member = set(), defaultdict(set), defaultdict(dict)
    for row in rows[PATHS]:
        sku, code, aid = key = (row["SKU"], row["客群编码"], row["解析客群编号"])
        baseline = members[key]
        require(all(row[k] == baseline[k] for k in ("厂家客群原文", "客群原文依据", "本款解析客群", "型号", "品牌", "通用客群")),
                "支撑路径与本款定位不符")
        qid, cid, sid = row["问题编号"], row["关注点编号"], row["卖点编号"]
        identity = (*key, qid, cid, sid)
        require(identity not in seen and all(row[k].strip() for k in ("问题编号", "购买问题", "关注点编号", "关注点", "选择标准", "取用依据")),
                "重复或不完整的直接支撑路径")
        seen.add(identity)
        uid, name, quote, external = points[sku, sid]
        require(row["本款解析卖点"] == name and row["厂家卖点引文"] == quote, "解析卖点或厂家卖点引文不符")
        facts.used[uid] = external
        linked_points[sku][sid] = uid
        supports[sku, code].add(sid)
        per_member[key][sid] = name
        g.link(uid, SUPPORT, ids[code], dict(sku=sku, code=code, audience_id=aid, point_id=sid, point=name,
               question_id=qid, question=row["购买问题"], criterion_id=cid, criterion=row["关注点"],
               standard=row["选择标准"], scope=row["支持范围"], source_quote=quote, reason=row["取用依据"]))

    pairs = {(sku, code) for sku, code, _ in members}
    for key, row in members.items():
        direct = per_member.get(key, {})
        expected = "有直接卖点" if direct else "仅有客群定位，直接支撑待核"
        require(row["支撑状态"] == expected and row["本款支撑卖点"] == " ｜ ".join(s+" "+name for s,name in direct.items()),
                "直接支撑与获批逐款归属不符")
    for code, row in groups.items():
        count = sum(c == code for _, c in pairs)
        supported = [s for (_, c), s in supports.items() if c == code]
        require(count and (count,len(supported),count-len(supported),sum(map(len,supported))) ==
                tuple(int(row[k]) for k in ("关联SKU数","有直接卖点SKU数","仅定位SKU数","本款卖点数")), "客群逐组计数不符 " + code)
    counts = dict(sku_groups=len(pairs), supported_sku_groups=len(supports), paths=len(seen),
                  covered_skus=len({s for s, _ in pairs}))
    require(all(v == review[k] for k,v in counts.items()), "获批客群关系总数不符")
    return dict(codes=ids, skus=sku_ids, originals=origins, points=linked_points), counts


def prepare(category, opt):
    review, rows = load_review(opt["review"], opt["approved_review_sha256"], (TABLE,MEMBERS,PATHS,ROSTER), OTHERS)
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    scope = {k:review[k] for k in ("project_id","category_code","snapshot")}
    require(scope == dict(project_id=fc["project_id"], category_code=fm["category"], snapshot=fm["batch_key"]) and
            all(category["scope"][k] == scope[k] for k in ("category_code","project_id")) and opt["edition"].strip(),
            "品类、版本或事实快照不符")
    dep = dependency(category, opt, fc, "parsed")
    skus, points = parsed_index(dep, scope, hash_of(fm), review)
    g = Graph(scope, opt["graph_name"], Facts(fc, fm, nodes), opt["edition"], relation_name="通用客群关联")
    audit, counts = attach(g, review, rows, skus, points)
    metadata = dict(previous=opt.get("previous"), review_status="approved", fact_manifest_hash=hash_of(fm),
                    approved_review_sha256=opt["approved_review_sha256"], parsed_manifest=dep[2], parsed_entry=dep[3].root,
                    relation_counts=dict(Counter(e["evidence"][0]["relation"] for e in g.edges.values())), **counts)
    return freeze_graph(g, opt, fc, opt["edition"], audit, metadata)


def query(brain, p, audit, *, sku=None, code=None, original=None, point=None):
    require((sku or code) and not (original and point) and (not (original or point) or sku), "查询条件无效")
    require((not sku or sku in audit["skus"]) and (not code or code in audit["codes"]), "未知 SKU 或客群")
    codes = {p.by_id[uid]:c for c,uid in audit["codes"].items() if not code or c == code}
    if sku:
        anchor = audit["skus"][sku]
        if original or point:
            anchor = audit["originals" if original else "points"].get(sku, {}).get(original or point)
            if anchor is None:
                return []
        source = p.by_id[anchor]
        hits = adjacent(brain, p, [source], "out")[source]
        codes = {s:c for s,c in codes.items() if s in hits}
    incoming = adjacent(brain, p, codes, "in") if codes else {}
    result = {}
    for slug, code in codes.items():
        for source, edge in incoming[slug].items():
            for ev in edge["evidence"]:
                if ev["relation"] not in (HAS, RAW, SUPPORT) or (sku and sku != ev["sku"]):
                    continue
                key = ev["sku"], code
                row = result.setdefault(key, dict(sku=ev["sku"], code=code, audience_page=slug, positioning=[],
                                                   originals=[], direct_support=[]))
                field = {HAS:"positioning", RAW:"originals", SUPPORT:"direct_support"}[ev["relation"]]
                row[field].append(dict(ev, page=source))
    documents = pages(brain, p, set(codes) | {p.by_id[audit["skus"][s]] for s, _ in result})
    for (member, _), row in result.items():
        row["definition"] = documents[row["audience_page"]]["data"]
        row["model"] = documents[p.by_id[audit["skus"][member]]]["data"]["model_name"]
        if point:
            row["direct_support"] = [v for v in row["direct_support"] if v["point_id"] == point]
        if original:
            row["originals"] = [v for v in row["originals"] if v["evidence_id"] == original]
            aids = {v["audience_id"] for v in row["originals"]}
            row["direct_support"] = [v for v in row["direct_support"] if v["audience_id"] in aids]
    return [result[k] for k in sorted(result)]


def execute(action, config, bindings, package=None, **filters):
    category, opt = options(config, bindings, "audience_graph")
    fc = load_config(ROOT / category["fact_config"])[0]
    loaded = (read_archive(category["scope"], opt, projection_config(fc,opt), package)
              if package else prepare(category,opt))
    _, cfg, m, projection, path = loaded
    require(m["approved_review_sha256"] == opt["approved_review_sha256"] and opt["edition"] == m["version"],
            "归档与获批版本绑定不符")
    if action == "build":
        return dict(package=str(path), **m)
    # For the MCP smoke check, follow a release-to-group edge with few native backlinks.
    incoming = Counter(b for _, b, _ in projection.links)
    sample = min((b for a,b,_ in projection.links if a == projection.root and b in projection.pages),
                 key=lambda b:(incoming[b], b))
    projection.example = [projection.root, sample]
    parsed = m["parsed_manifest"]
    upstream = read(opt["parsed_config"])
    upstream.update(graph_code=format_graph_code(upstream["graph_code"], dict(category["scope"], scope_suffix="")),
                    graph_name=upstream["graph_name"].format(**category["scope"],scope_suffix=""))
    dep_cfg = projection_config(cfg, upstream)

    def before(brain, client):
        require(parsed["graph"] == upstream["graph_code"] and activate(brain, client,
                SimpleNamespace(source=projection.source, root=m["parsed_entry"]), dep_cfg, parsed, False)["is_current"],
                "本批解析卖点图已换版")

    def after(brain, client, p):
        state = activate(brain, client, p, cfg, m, action == "publish")
        require(state["is_current"], "客群图不是当前版本")
        if action == "verify":
            state["directions"] = check_directions(brain, p)
        if action == "query":
            state["rows"] = query(brain, p, read(path/"review.json"), **filters)
        return state

    if action == "query":
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name == cfg["publish"]["expected_target_name"]
                and target.source == projection.source, "查询目标或来源不符")
        brain = Brain(target)
        require(brain.preflight()["action"] == "reuse", "目标脑未就绪")
        client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, target.source)
        before(brain, client)
        return dict(after(brain, client, projection), brain_id=target.expected_brain_id, source=target.source)

    receipt = deliver("publish" if action == "publish" else "verify", cfg, m, projection, opt.get("target"),
                      after, before_verify=before)
    return dict(receipt, package=str(path), relation_counts=m["relation_counts"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("build", "publish", "verify", "query"))
    for key in ("config","bindings","package"):
        cli.add_argument("--"+key, type=Path, required=key!="package")
    for key in ("sku","code","original","point"):
        cli.add_argument("--"+key)
    args = vars(cli.parse_args())
    try:
        print(canonical(execute(**args)))
    except (ValueError, OSError, KeyError, RuntimeError, TypeError) as exc:
        cli.exit(1, str(exc)+"\n")
