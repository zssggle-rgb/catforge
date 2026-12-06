"""Build and publish a category's SKU-level parsed selling points from verified profile results."""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
for directory in ("industry_graph", "sku_profiles", "category_research"):
    sys.path.insert(0, str(ROOT / "tools" / directory))

from analysis import index
from audit import read_profile_sources, verify_item_quotes
from compact import excerpts
from field_dictionary import load_dictionary
from graph import Facts, Graph, require
from industry import activate, freeze_graph, projection_config, read, read_archive
from inventory import product_inputs
from publish import canonical, deliver, hash_of, load_package
from review import load_config

SELLS = "sku_parsed_selling_point"
HAS, FROM, PARAM = "有解析卖点", "提炼自", "关联本款参数"


def options(config, bindings):
    profile, local = read(config), read(bindings)
    research_config = ROOT / profile["category_research_config"]
    category = read(research_config)
    base = read(config.parent / profile["parsed_graph"])
    require(set(local) <= {"publication", "skus", "edition", "previous", "data_root", "profiles", "packages",
                           "facts", "research", "target", "expected_target_name", "source_id"}, "未知部署配置项")
    scope = category["scope"]
    require(all(scope[k] == profile[k] for k in ("category_code", "project_id")), "画像与研究品类不符")
    publication = local["publication"]
    require(publication in ("trial", "category"), "须指定 trial 或 category 发布范围")
    variables = dict(scope, scope_suffix="-trial" if publication == "trial" else "")
    opt = {**base, **local}
    opt["graph_code"] = base["graph_code"].format_map(variables).lower()
    require(re.fullmatch("[a-z0-9-]+", opt["graph_code"]), "图编码无效")
    opt["graph_name"] = base["graph_name"].format_map(variables) + (" · 试跑" if publication == "trial" else "")
    data_root = bindings.parent / local.get("data_root", ".")
    opt["profiles"] = bindings.parent / local["profiles"] if "profiles" in local else data_root / profile["output"]
    if "research" in local:
        opt["research"] = bindings.parent / local["research"]
    elif "research" in profile:
        opt["research"] = data_root / profile["research"]
    for key in ("facts", "packages", "target"):
        if key in local:
            opt[key] = bindings.parent / local[key]
    return profile, research_config, category, opt


def select_skus(opt, run, facts):
    roster = run["sku_order"]
    require(isinstance(roster, list) and len(set(roster)) == len(roster), "画像批次名单无效")
    selected = opt.get("skus", roster)
    require(isinstance(selected, list) and selected and len(selected) == len(set(selected))
            and all(isinstance(s, str) and re.fullmatch("[A-Za-z0-9_-]+", s) for s in selected)
            and set(selected) <= set(roster) & facts.skus.keys(), "选定型号不在同批画像及事实清单中")
    if opt["publication"] == "trial":
        require("skus" in opt, "试跑必须显式列出型号")
    else:
        require(set(selected) == facts.skus.keys(), "品类发布须覆盖整个事实名单")
    return sorted(selected)


def emit_sku(g, product, result, receipt, dictionary):
    sku, facts = result["sku"], g.facts
    sku_id = facts.sku(sku, product["model"])
    digest = receipt["original_sha256"]
    g.link(g.root, "收录型号", sku_id, {"sku": sku, "result_sha256": digest})
    sources, parameters = {}, {}
    for ref, slot in result["source_slots"].items():
        n = facts.statements[sku][slot["row_id"], slot["slot"]]
        require(n["kind"] == slot["kind"] and n["data"]["source_table"] ==
                facts.cfg["inputs"]["sku_selling_points"]["table"], f"{ref} 厂家原文来源不符")
        sources[ref] = n
    for ref, param in result["parameters"].items():
        n = facts.params[sku, param["field"]]
        require(n["evidence"]["table"] == facts.cfg["inputs"]["sku_attributes"]["table"] and
                canonical(n["data"]["raw"]) == canonical(param["raw"]), f"{ref} 本款参数来源或原值不符")
        parameters[ref] = n
    endpoints = {**sources, **parameters}
    items = {}
    selling_points = index([item for item in result["items"] if item["dimension"] == "卖点"], "id")
    verify_item_quotes(selling_points, excerpts(result["source_slots"]))
    for key, item in selling_points.items():
        require(set(item["knowledge"]) <= result["industry_knowledge"].keys(), f"{key} 行业知识编号不符")
        data = dict(item, sku=sku, model=result["model"], fact_snapshot=result["fact_snapshot"],
                    result_sha256=digest, profile_version=result["version"], skill_version=result["skill_version"],
                    skill_sha256=result["skill_sha256"], review_status=result["review_status"],
                    industry_research_id=result["industry_research_id"])
        uid = g.node(SELLS, [result["fact_snapshot"], sku, digest, key], item["name"], data)
        items[key] = uid
        g.link(sku_id, HAS, uid, {"sku": sku, "item": key, "result_sha256": digest})
        for e in item["evidence"]:
            n = sources[e["ref"]]
            g.link(uid, FROM, facts.ref(n["id"]), dict(n["evidence"], ref=e["ref"], excerpt=e["excerpt"],
                                                      fact_id=n["id"], evidence_id=result["source_slots"][e["ref"]]["evidence_id"]))
    require(items, "没有解析卖点")
    linked = set()
    for e in result["relations"]:
        if e["relation"] != PARAM:
            require(e["to"] not in parameters, f"{e['from']} → {e['to']} 参数关系类型错误")
            continue
        ref, key = e["to"], e["from"]
        require(key in items and ref in parameters and ref in e["evidence"]
                and set(e["evidence"]) <= endpoints.keys(), f"{key} → {ref} 参数关系或依据不符")
        n = parameters[ref]
        field = n["data"]["field"]
        ev = dict(field=field, raw=n["data"]["raw"], source_table=n["evidence"]["table"],
                  evidence_id=result["parameters"][ref]["evidence_id"],
                  references=[{"ref": k, "fact_id": facts.ref(endpoints[k]["id"])} for k in e["evidence"]])
        if dictionary is not None:
            note = dictionary.fields[field]
            ev.update(field_meaning=note["meaning"], field_boundary=note["boundary"], field_status=note["status"])
        if e.get("scope"):
            ev["scope"] = e["scope"]
        g.link(items[key], PARAM, facts.ref(n["id"]), ev)
        linked.add(key)
    return {"sku_node": sku_id, "items": items, "without_parameter": sorted(items.keys() - linked),
            "result_sha256": digest, "profile_version": result["version"]}


def prepare(profile, research_config, category, opt):
    fc, fm, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    facts = Facts(fc, fm, nodes)
    run = read(opt["profiles"] / "运行清单.json")
    scope = {k: run[k] for k in ("project_id", "category_code", "snapshot")}
    require(scope == dict(project_id=fc["project_id"], category_code=fm["category"], snapshot=fm["batch_key"])
            and all(scope[k] == profile[k] for k in ("project_id", "category_code")), "画像与事实快照不相符")
    dictionary = None
    if "field_dictionary" in run:
        require("research" in opt, "带字段注释的批次缺少同版研究文件配置")
        report = read(opt["research"])
        dictionary = load_dictionary(research_config, report, fc)
        require(run["field_dictionary"] == dictionary.stamp and run["research_sha256"] == hash_of(report)
                and all(report["scope"][k] == v for k, v in scope.items()), "研究或字段字典与画像运行清单不符")
        knowledge = index(report["knowledge"], "id")
    statement_source, parameter_source = run["source_tables"]
    source_cfg = dict(scope, statement_source=statement_source, parameter_source=parameter_source)
    for key, alias in (("sku_attributes", parameter_source), ("sku_selling_points", statement_source)):
        table = fc["inputs"][key]["table"]
        require(alias in (table, table.rsplit(".", 1)[-1]), "画像源表与事实配置不符")
    selected = select_skus(opt, run, facts)
    grouped, selected_set = defaultdict(list), set(selected)
    for n in nodes:
        if n["data"].get("model_code") in selected_set:
            grouped[n["kind"]].append(n["data"])
    products, _, _ = product_inputs(grouped)
    edition = opt["edition"]
    require(isinstance(edition, str) and edition.strip(), "缺少发布版本")
    g = Graph(scope, opt["graph_name"], facts, edition, relation_name="解析卖点关联")
    coverage = {}
    for sku in selected:
        try:
            result, receipt = read_profile_sources(opt["profiles"] / sku, sku, products[sku], source_cfg, run)
            if dictionary is not None:
                require(result["industry_research_id"] == report["run_id"]
                        and result["industry_version"] == report["scope"]["version"], "画像引用的研究版本不符")
                require(all(knowledge.get(k) == v for k, v in result["industry_knowledge"].items()), "行业知识条目不符")
            coverage[sku] = emit_sku(g, products[sku], result, receipt, dictionary)
        except (KeyError, IndexError, TypeError, ValueError, OSError) as exc:
            raise ValueError(f"{sku} 入图核对失败：{exc}") from exc
    counts = Counter({k: 0 for k in (HAS, FROM, PARAM)})
    for edge in g.edges.values():
        counts.update({ev["relation"] for ev in edge["evidence"] if ev["relation"] in counts})
    audit = dict(skus=coverage, relation_counts=dict(counts))
    metadata = dict(previous=opt.get("previous"), review_status="candidate", fact_manifest_hash=hash_of(fm),
                    profile_manifest_hash=hash_of(run), research_hash=run["research_sha256"],
                    skill_version=run["skill_version"], skill_sha256=run["skill_sha256"],
                    publication=opt["publication"], sku_count=len(selected))
    if dictionary is not None:
        metadata["field_dictionary"] = dictionary.stamp
    return freeze_graph(g, opt, fc, edition, audit, metadata)


def execute(action, config, bindings, package=None, sku=None, report_dir=None, *, show_timings=False):
    require(not show_timings or action == "publish", "--timings 适用于 publish")
    started = perf_counter()
    if action == "audit":
        require(package and report_dir, "逐款验收须指定已发布的图包和报告目录")
    profile, rc, category, opt = options(config, bindings)
    if package:
        cfg = projection_config(load_config(ROOT / category["fact_config"])[0], opt)
        _, cfg, manifest, projection, path = read_archive(category["scope"], opt, cfg, package)
        if "skus" in opt:
            require(set(opt["skus"]) == read(path / "review.json")["skus"].keys(), "归档型号与配置的发布范围不符")
    else:
        _, cfg, manifest, projection, path = prepare(profile, rc, category, opt)
    if action == "build":
        return dict(package=str(path), **manifest, coverage=read(path / "review.json")["relation_counts"])
    if action == "query":
        from queries import inspect_sku
        return inspect_sku(cfg, manifest, opt, projection, path, sku)
    if action == "audit":
        from batch_check import audit_release
        def check_batch(brain, client, p):
            current = activate(brain, client, p, cfg, manifest, False)
            require(current["is_current"], "指定版本并非当前发布版本")
            return dict(current, audit=audit_release(brain, p, manifest, opt, path, report_dir))

        return deliver("verify", cfg, manifest, projection, opt.get("target"), check_batch)
    require(action in ("publish", "verify"), "未知操作")
    prepared = perf_counter()
    timings = {} if show_timings else None
    receipt = deliver(action, cfg, manifest, projection, opt.get("target"),
                      lambda brain, client, p: activate(brain, client, p, cfg, manifest, action == "publish"),
                      timings=timings)
    if timings is not None:
        finished = perf_counter()
        timings.update(prepare=prepared - started, publish_other=finished - prepared - timings["native_write"],
                       total=finished - started)
        receipt["timings_seconds"] = {k: round(v, 3) for k, v in timings.items()}
    return dict(receipt, version=manifest["version"], sku_count=manifest["sku_count"], package=str(path))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "publish", "verify", "query", "audit"))
    parser.add_argument("--config", type=Path, required=True, help="品类画像配置")
    parser.add_argument("--bindings", type=Path, required=True)
    parser.add_argument("--package", type=Path, help="直接回放不可变版本包")
    parser.add_argument("--sku", help="查询本款解析卖点和双向关联")
    parser.add_argument("--report-dir", type=Path, help="逐款验收 CSV 和汇总 JSON 的输出目录")
    parser.add_argument("--timings", action="store_true", help="显示发布各阶段耗时（秒）")
    args = parser.parse_args()
    if (args.action == "query") != bool(args.sku):
        parser.error("query 需要 --sku，其他操作通过配置指定发布范围")
    if (args.action == "audit") != bool(args.report_dir):
        parser.error("audit 需要 --report-dir")
    try:
        print(canonical(execute(args.action, args.config, args.bindings, args.package, args.sku, args.report_dir,
                                show_timings=args.timings)))
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        parser.exit(1, canonical({"action": args.action, "error": str(exc)}) + "\n")
