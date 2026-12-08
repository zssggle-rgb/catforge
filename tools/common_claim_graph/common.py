"""Publish reviewed category benefits from original manufacturer evidence."""

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/industry_graph"))
from graph import Facts, Graph, require
from industry import activate, freeze, freeze_graph, projection_config, read, read_archive
from publish import Brain, Target, canonical, connect_team, deliver, hash_of, load_config, load_package

COMMON = "common_selling_point"
CATEGORY, EXPRESSES, HAS, KNOWLEDGE = "有通用卖点", "表达", "具有通用卖点", "对应行业知识"
TABLE, LINKS, SLOTS = "卖点候选表.csv", "原文关联.csv", "逐栏核对.csv"
FIELDS = {"原文标题": "title", "原文说明": "description"}


class SlotReview(TypedDict):
    sku: str
    ref: str
    status: str
    codes: list[str]
    evidence_id: str


def options(config, bindings, graph_setting="common_claim_graph"):
    profile, local = read(config), read(bindings)
    rc = ROOT / profile["category_research_config"]
    category, base = read(rc), read(config.parent / profile[graph_setting])
    scope = category["scope"]
    require(all(scope[k] == profile[k] for k in ("category_code", "project_id")), "配置品类不符")
    allowed = {"review", "approved_review_sha256", "edition", "previous", "facts", "packages", "target",
               "source_id", "expected_target_name", "industry_package", "parsed_package"}
    ordered = ("audience", "scene", "task", "criterion", "battlefield")
    graph_keys = [key + "_graph" for key in ordered]
    parents = ordered[:graph_keys.index(graph_setting)] if graph_setting in graph_keys else ()
    allowed.update(key + "_package" for key in parents)
    if graph_setting == "battlefield_graph":
        allowed.update(("profiles", "research"))
    scope_names = dict(scope)
    if graph_setting == "competitor_graph":
        allowed.update(("brand", "top_n", "excel_scope"))
        brand = local.get("brand")
        require(isinstance(brand, str) and brand and brand == brand.strip(), "竞品榜需指定本品品牌")
        scope_names.update(brand=brand, brand_key=hash_of(brand)[:24])
    require(set(local) <= allowed, "未知部署配置项")
    opt = {**base, **local}
    opt["graph_name"] = base["graph_name"].format_map(scope_names)
    opt["graph_code"] = base["graph_code"].format_map(scope_names).lower()
    require(re.fullmatch("[a-z0-9-]+", opt["graph_code"]), "图编码无效")
    for k in ("facts", "review", "packages", "target", "industry_package", "parsed_package", "audience_package", "scene_package", "task_package", "criterion_package", "profiles", "research", "excel_scope"):
        if k in opt:
            opt[k] = bindings.parent / Path(opt[k]).expanduser()
    if graph_setting == "common_claim_graph" and profile.get("common_claim_knowledge"):
        opt["knowledge"] = config.parent / profile["common_claim_knowledge"]
    if "knowledge" in opt or graph_setting == "battlefield_graph":
        opt["industry_config"] = rc.parent / category["industry_graph"]
    if "parsed_package" in opt or graph_setting in graph_keys:
        opt["parsed_config"] = config.parent / profile["parsed_graph"]
    for key in parents:
        opt[key + "_config"] = config.parent / profile[key + "_graph"]
    if graph_setting == "battlefield_graph":
        opt["market_rules"] = config.parent / profile["market_battlefields"]
    return category, opt


def load_review(directory, approved_hash, tables=(TABLE, LINKS, SLOTS), other=("粗组去向.csv",)):
    receipt = (directory / "核对.json").read_bytes()
    require(hashlib.sha256(receipt).hexdigest() == approved_hash, "审定的核对清单摘要不符")
    m = json.loads(receipt)
    require(set(m["files"]) == set(tables) | set(other), "审阅包文件不完整")
    rows = {}
    for name, sha in m["files"].items():
        path = directory / name
        require(hashlib.sha256(path.read_bytes()).hexdigest() == sha, "文件摘要不符 " + name)
        if name in tables:
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows[name] = list(csv.DictReader(stream))
    return m, rows


def pin_review(directory, approved_hash, root):
    require(isinstance(approved_hash, str) and re.fullmatch("[0-9a-f]{64}", approved_hash), "审定摘要格式无效")
    target = Path(root) / approved_hash
    if target.exists():
        load_review(target, approved_hash)
        return target
    receipt = (Path(directory) / "核对.json").read_bytes()
    require(hashlib.sha256(receipt).hexdigest() == approved_hash, "审定的核对清单摘要不符")
    declared = json.loads(receipt)["files"]
    names = {TABLE, LINKS, SLOTS, "粗组去向.csv"}
    require(set(declared) == names, "审阅包文件不完整")
    files = {}
    for name in sorted(names):
        files[name] = (Path(directory) / name).read_bytes()
        require(hashlib.sha256(files[name]).hexdigest() == declared[name], "文件摘要不符 " + name)
    files["核对.json"] = receipt
    freeze(target, files)
    return target


def original_slots(facts, rows):
    slots, seen = {}, set()
    for row in rows:
        sku = row["SKU"]
        table, row_id, slot = row["原表证据"].rsplit(":", 2)
        identity = sku, int(row_id), int(slot)
        node = facts.claims[identity]
        data = node["data"]
        ref = sku, row["条目"]
        require(ref not in slots and identity not in seen and int(row["槽位"]) == int(slot)
                and table in (data["source_table"], data["source_table"].rsplit(".", 1)[-1])
                and all((data[k] or "").strip() == row[f] for f, k in FIELDS.items()), "厂家原文或身份不符 " + str(ref))
        facts.sku(sku, row["型号"])
        slots[ref] = node, row
        seen.add(identity)
    require(seen == facts.claims.keys(), "逐栏清单未完整覆盖事实快照")
    return slots


def attach_review(g, review, rows):
    facts = g.facts
    slots = original_slots(facts, rows[SLOTS])
    definitions = {r["编码"]: r for r in rows[TABLE]}
    require(0 < len(definitions) == len(rows[TABLE]) == review["categories"] <= 50
            and len(slots) == review["slots"] and len(facts.skus) == review["skus"], "清单规模不符")
    member_codes, by_code, members, ids = defaultdict(set), defaultdict(set), defaultdict(set), {}
    for code, d in definitions.items():
        require(code.strip() and d["通用卖点"] and d["定义"] and d["代表例子"] and d["易混反例"], "定义或例证不完整")
        uid = g.node(COMMON, [code], d["通用卖点"], dict(code=code, definition=d["定义"], example=d["代表例子"],
                     counterexample=d["易混反例"], contrast=d["反例所属"], review_version=review["version"],
                     original_count=int(d["关联原文数"]), sku_count=int(d["SKU数"]), review_status="approved"))
        ids[code] = uid
        g.link(g.root, "收录通用卖点", uid, {"code": code})
        g.link(facts.ref(facts.category), CATEGORY, uid, {"code": code})
    for row in rows[LINKS]:
        sku, code = row["SKU"], row["编码"]
        ref = sku, row["原文编号"]
        node, slot = slots[ref]
        require(code in ids and row["通用卖点"] == definitions[code]["通用卖点"] and
                all(row[k] == slot[k] for k in ("原表证据", "原JSON摘要", "型号", "品牌", "原文标题", "粗组")),
                "归属与原文清单不符 " + str(ref))
        data = node["data"]
        field = FIELDS[row["字段"]]
        raw = data[field] or ""
        pos = int(row["起点"])
        start = len(raw) - len(raw.lstrip()) + pos
        quote = row["证据原句"]
        require(pos >= 0 and quote and raw[start:start + len(quote)] == quote and row["判据"], "原句或位置不符 " + str(ref))
        ev = dict(sku=sku, code=code, evidence_id=row["原表证据"], source_table=data["source_table"],
                  row_id=data["row_id"], slot=data["slot"], field=field, start=start, quote=quote,
                  reason=row["判据"], method=row["判定方式"], confidence=row["证据等级"])
        g.link(facts.ref(node["id"]), EXPRESSES, ids[code], ev)
        member_codes[ref].add(code)
        by_code[code].add(ref)
        members[sku, code].add(node["id"])
    require(sum(map(len, by_code.values())) == review["links"], "原文归属计数不符")
    for code, d in definitions.items():
        group = by_code[code]
        require(group and len(group) == int(d["关联原文数"]) and len({sku for sku, _ in group}) == int(d["SKU数"]),
                "通用卖点计数不符 " + code)
    for (sku, code), source_ids in members.items():
        g.link(facts.sku(sku), HAS, ids[code], dict(sku=sku, code=code, source_ids=sorted(source_ids)))
    audit: dict[str, SlotReview] = {}
    for ref, (node, row) in slots.items():
        assigned = member_codes[ref]
        require(assigned == set(row["候选编码"].split()) and len(assigned) == int(row["归入项数"])
                and bool(assigned) == (row["状态"] == "有原文关联"), "逐栏处置不符 " + str(ref))
        audit[facts.ref(node["id"])] = dict(sku=ref[0], ref=ref[1], status=row["状态"], codes=sorted(assigned),
                                 evidence_id=row["原表证据"])
    counts = Counter(v["status"] for v in audit.values())
    require(dict(counts) == review["statuses"] and len(slots) - counts["有原文关联"] == review["unlinked"],
            "逐栏处置统计不符")
    return ids, dict(originals=audit, codes=ids, skus={s: n["id"] for s, n in facts.skus.items()})


def change_counts(before, after):
    def entries(audit):
        return {(uid, code) for uid, r in audit["originals"].items() for code in r["codes"]}

    old, new = entries(before), entries(after)
    prior_codes, current_codes = set(before["codes"]), set(after["codes"])
    return dict(added_codes=sorted(current_codes - prior_codes), removed_codes=sorted(prior_codes - current_codes),
                added_original_links=len(new - old), removed_original_links=len(old - new))


def dependency(category, opt, fact_cfg, key):
    settings = read(opt[key + "_config"])
    scope = category["scope"]
    settings["graph_code"] = settings["graph_code"].format(**scope, scope_suffix="").lower()
    settings["graph_name"] = settings["graph_name"].format(**scope, scope_suffix="")
    cfg = projection_config(fact_cfg, settings)
    return read_archive(scope, settings, cfg, opt[key + "_package"])


def attach_knowledge(g, ids, category, opt, fact_cfg, fact_hash):
    if "knowledge" not in opt:
        return {}
    mapping = read(opt["knowledge"])
    require(all(mapping[k] == g.scope[k] for k in ("category_code", "project_id")), "行业映射品类不符")
    _, _, manifest, projection, directory = dependency(category, opt, fact_cfg, "industry")
    require(manifest["fact_manifest_hash"] == fact_hash and manifest["scope"]["snapshot"] == g.facts.batch,
            "行业版本引用的事实包不符")
    nodes = {}
    for line in (directory / "nodes.jsonl").read_text().splitlines():
        n = json.loads(line)
        nodes.setdefault((n["kind"], n["title"]), []).append(n["id"])
    for code, entries in mapping["links"].items():
        for kind, title, scope in entries:
            matches = nodes.get((kind, title), [])
            require(code in ids and len(matches) == 1 and scope.strip(), "行业映射无唯一目标或缺少适用范围 " + code)
            uid = matches[0]
            slug = projection.by_id[uid]
            g.facts.used[uid] = (uid, slug, projection.proofs[slug])
            g.link(ids[code], KNOWLEDGE, uid, dict(code=code, scope=scope, title=title, kind=kind, industry_batch=manifest["batch_key"]))
    return dict(industry_manifest_hash=hash_of(manifest), knowledge_mapping_hash=hash_of(mapping))


def prepare(category, opt):
    pinned = pin_review(opt["review"], opt["approved_review_sha256"], opt["packages"] / opt["graph_code"] / "review-inputs")
    review, rows = load_review(pinned, opt["approved_review_sha256"])
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    scope = {k: review[k] for k in ("project_id", "category_code", "snapshot")}
    require(all(scope[k] == category["scope"][k] for k in ("project_id", "category_code"))
            and scope == dict(project_id=fc["project_id"], category_code=fm["category"], snapshot=fm["batch_key"]),
            "审阅包和事实快照不符")
    require(opt["edition"].strip(), "发布版本为空")
    g = Graph(scope, opt["graph_name"], Facts(fc, fm, nodes), opt["edition"], relation_name="通用卖点关联")
    ids, audit = attach_review(g, review, rows)
    extra = attach_knowledge(g, ids, category, opt, fc, hash_of(fm))
    if opt.get("previous"):
        require(re.fullmatch("[0-9a-f]{64}", opt["previous"]), "前版批次标识无效")
        prior = opt["packages"] / opt["graph_code"] / opt["previous"]
        _, _, previous, _, _ = read_archive(scope, opt, projection_config(fc, opt), prior)
        require(previous["batch_key"] == opt["previous"], "前版批次目录不符")
        extra["changes"] = change_counts(read(prior / "review.json"), audit)
    counts = Counter(e["evidence"][0]["relation"] for e in g.edges.values())
    return freeze_graph(g, opt, fc, opt["edition"], audit, dict(review_status="approved",
        previous=opt.get("previous"), fact_manifest_hash=hash_of(fm), approved_review_sha256=opt["approved_review_sha256"],
        relation_counts=dict(counts), sku_count=review["skus"], original_count=review["slots"], unlinked=review["unlinked"], **extra))


def execute(action, config, bindings, package=None, *, sku=None, code=None, original=None):
    category, opt = options(config, bindings)
    if package:
        cfg = projection_config(load_config(ROOT / category["fact_config"])[0], opt)
        loaded = read_archive(category["scope"], opt, cfg, package)
    else:
        loaded = prepare(category, opt)
    _, cfg, manifest, projection, path = loaded
    if action == "build":
        return dict(package=str(path), **manifest)
    from lookup import check_directions, lookup
    if action == "query":
        target = Target.load(opt.get("target") or os.environ[cfg["publish"]["target_config_env"]])
        require(target.expected_brain_id and target.name == cfg["publish"]["expected_target_name"]
                and target.source == projection.source, "查询目标不符")
        brain = Brain(target)
        require(brain.preflight()["action"] == "reuse", "目标脑未就绪")
        client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, projection.source)
        state = activate(brain, client, projection, cfg, manifest, False)
        require(state["is_current"], "查询版本不是当前版本")
        return dict(state, brain_id=target.expected_brain_id, source=target.source,
                    result=lookup(brain, client, projection, category, opt, cfg, manifest, path, sku, code, original))

    def after(brain, client, p):
        active = activate(brain, client, p, cfg, manifest, action == "publish")
        require(active["is_current"], "归档包不是当前发布版本")
        if action == "verify":
            return dict(active, checked=check_directions(brain, p))
        return active
    receipt = deliver("publish" if action == "publish" else "verify", cfg, manifest, projection, opt.get("target"), after)
    return dict(receipt, package=str(path), relation_counts=manifest["relation_counts"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "publish", "verify", "query"))
    for key in ("config", "bindings", "package"):
        parser.add_argument("--" + key, type=Path, required=key != "package")
    parser.add_argument("--sku")
    parser.add_argument("--code")
    parser.add_argument("--original", help="限定本款原文编号，需要 --sku")
    args = parser.parse_args()
    if (args.action == "query") != bool(args.sku or args.code) or (args.original and not args.sku):
        parser.error("query 需指定 --sku 或 --code，可组合使用")
    try:
        print(canonical(execute(args.action, args.config, args.bindings, args.package, sku=args.sku,
                                code=args.code, original=args.original)))
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        parser.exit(1, str(exc) + "\n")
