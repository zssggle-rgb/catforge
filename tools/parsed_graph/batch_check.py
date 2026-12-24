"""Read a release in both directions and compare each SKU directly with its saved JSON."""

import csv
import hashlib
import json
from collections import defaultdict

from graph import require
from industry import read
from publish import canonical, digest, hash_of, literal
from queries import link_index, neighbours, trace_sku


COUNT_FIELDS = ("原卖点", "原文关联", "参数关联", "有参数的卖点", "正查卖点", "正查原文",
                "正查参数", "反查所属SKU", "原文反查卖点", "参数反查卖点")


def native_readers(brain, p):
    pages = {}
    adjacency = {"out": defaultdict(dict), "in": defaultdict(dict)}
    slugs = sorted(p.proofs)
    # Bound each SQL argument (including UTF-8) below the host's argv limit.
    for start in range(0, len(slugs), 180):
        chunk = slugs[start:start + 180]
        keys = ",".join(map(literal, chunk))
        query = ("select json_build_array(slug,compiled_truth) from pages where deleted_at is null "
                 f"and source_id={literal(p.source)} and slug in ({keys})")
        for line in brain.sql(query).splitlines():
            slug, body = json.loads(line)
            require(digest(body.strip()) == p.proofs[slug][-1], f"页面内容与发布版本不同 {slug}")
            pages[slug] = json.loads(body.strip().split("\n\n", 1)[1])
        for direction, index in adjacency.items():
            index.update(neighbours(brain, p, chunk, direction))
    require(pages.keys() == p.proofs.keys(), "测试脑缺少发布页或被引用的事实页")

    def adjacent(keys, direction):
        return {k: adjacency[direction].get(k, {}) for k in keys}

    return pages.__getitem__, adjacent


def compare_original(result, sha, trace, native_fact):
    sku = result["sku"]
    require((sku, result["model"]) == (trace["SKU"], trace["型号"]), "SKU 或型号不同")
    source = result["source_slots"]
    params = result["parameters"]
    original = {i["id"]: i for i in result["items"] if i["dimension"] == "卖点"}
    points = {p["编号"]: p for p in trace["解析卖点"]}
    require(original.keys() == points.keys(), "解析卖点编号集合不同")
    parameter_edges = set()
    for ref in result["relations"]:
        if ref["relation"] == "关联本款参数":
            dest = params[ref["to"]]
            parameter_edges.add(canonical([ref["from"], dest["field"], dest["raw"], dest["evidence_id"],
                                           ref["evidence"], ref.get("scope") or None]))
    actual_params = set()
    for key, item in original.items():
        p = points[key]
        data = p["解析记录"]
        require(all(data[k] == v for k, v in item.items()) and data["result_sha256"] == sha
                and data["sku"] == sku and data["fact_snapshot"] == result["fact_snapshot"],
                f"{key} 解析条目内容、归属或来源摘要不同")
        require(p["归属依据"] == [dict(item=key, sku=sku, result_sha256=sha, relation="有解析卖点")],
                f"{key} 所属 SKU 关系不同")
        actual_quotes = set()
        for slot in p["厂家原文"]:
            for e in slot["关系依据"]:
                ref = e["ref"]
                s = source[ref]
                require((s["kind"], s["row_id"], s["slot"], s["title"], s["description"]) ==
                        (slot["类型"], slot["行"], slot["栏"], slot["标题"], slot["说明"])
                        and (e["row_id"], e["slot"], e["evidence_id"], e["source_table"]) ==
                        (s["row_id"], s["slot"], s["evidence_id"], slot["原表"])
                        and e["relation"] == "提炼自", f"{key}/{ref} 厂家栏目或依据不同")
                actual_quotes.add((ref, e["excerpt"]))
        require(actual_quotes == {(e["ref"], e["excerpt"]) for e in item["evidence"]},
                f"{key} 对应的厂家原文或引文不同")
        for param in p["本款属性"]:
            for e in param["关系依据"]:
                require((e["relation"], e["field"], e["raw"]) ==
                        ("关联本款参数", param["字段"], param["原值"]), f"{key} 参数事实不同")
                refs = []
                for r in e["references"]:
                    ref = r["ref"]
                    n = native_fact(r["fact_id"])
                    d = n["data"]
                    require(d["model_code"] == sku, f"{key}/{ref} 证据属于其他 SKU")
                    if ref in params:
                        expected = params[ref]
                        require(n["kind"] == "parameter" and (d["field"], d["raw"]) ==
                                (expected["field"], expected["raw"]), f"{key}/{ref} 参数证据不同")
                    else:
                        s = source[ref]
                        require((n["kind"], d["row_id"], d["slot"]) ==
                                (s["kind"], s["row_id"], s["slot"]), f"{key}/{ref} 原文证据不同")
                    refs.append(ref)
                actual_params.add(canonical([key, param["字段"], param["原值"], e["evidence_id"],
                                             refs, e.get("scope") or None]))
    require(actual_params == parameter_edges, "本款参数关联、原值、引用或适用条件不同")


def audit_release(brain, p, manifest, opt, path, output):
    roster = read(opt["profiles"] / "运行清单.json")
    require(hash_of(roster) == manifest["profile_manifest_hash"], "输入运行清单与发布清单不同")
    coverage = read(path / "review.json")["skus"]
    selected = opt.get("skus", roster["sku_order"])
    require(set(selected) == coverage.keys() and len(selected) == len(coverage), "验收 SKU 名单不同")
    page, adjacent = native_readers(brain, p)
    out_index, in_index = link_index(p)
    rows = []
    for sku in selected:
        row = {"SKU": sku, "品牌": "", "型号": "", "原JSON_SHA256": "", **dict.fromkeys(COUNT_FIELDS, ""),
               "结果": "差异", "说明": ""}
        try:
            folder = opt["profiles"] / sku
            raw = (folder / "五维分析.json").read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            result = json.loads(raw)
            receipt = read(folder / "执行记录.json")
            require(receipt["sku"] == result["sku"] == sku and receipt["state"] == "已校验"
                    and receipt["original_sha256"] == sha == coverage[sku]["result_sha256"], "原 JSON 摘要或归属不同")
            items = [i for i in result["items"] if i["dimension"] == "卖点"]
            params = {(e["from"], e["to"]) for e in result["relations"] if e["relation"] == "关联本款参数"}
            row.update(品牌=result["brand"], 型号=result["model"], 原JSON_SHA256=sha, 原卖点=len(items),
                       原文关联=sum(len({e["ref"] for e in i["evidence"]}) for i in items),
                       参数关联=len(params), 有参数的卖点=len({k for k, _ in params}))
            detail = trace_sku(p, coverage[sku], page, adjacent, out_index, in_index, with_evidence=True)
            points, reverse = detail["解析卖点"], detail["原文与属性反查"]
            back = adjacent([p.by_id[n] for n in coverage[sku]["items"].values()], "in")
            sku_slug = p.by_id[coverage[sku]["sku_node"]]
            row.update(正查卖点=len(points), 正查原文=sum(len(i["厂家原文"]) for i in points),
                       正查参数=sum(len(i["本款属性"]) for i in points),
                       反查所属SKU=sum(sku_slug in v for v in back.values()),
                       原文反查卖点=sum(len(v["解析卖点"]) for v in reverse if v["类型"] != "parameter"),
                       参数反查卖点=sum(len(v["解析卖点"]) for v in reverse if v["类型"] == "parameter"))
            for original, forward, backward in (("原卖点", "正查卖点", "反查所属SKU"),
                                                ("原文关联", "正查原文", "原文反查卖点"),
                                                ("参数关联", "正查参数", "参数反查卖点")):
                require(row[original] == row[forward] == row[backward], f"{original} 正反向数量不同")
            compare_original(result, sha, detail, lambda uid: page(p.by_id[uid]))
            row["结果"] = "一致"
        except (KeyError, ValueError, OSError, TypeError) as exc:
            row["说明"] = str(exc)
        rows.append(row)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "逐款核对.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    failures = [r["SKU"] for r in rows if r["结果"] != "一致"]
    totals = {k: sum(r[k] for r in rows if isinstance(r[k], int)) for k in COUNT_FIELDS}
    summary = dict(批次=manifest["batch_key"], 输入清单摘要=manifest["profile_manifest_hash"],
                   总款数=len(rows), 一致=len(rows)-len(failures), 差异SKU=failures, 汇总=totals)
    (output / "核对汇总.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    require(not failures, f"{len(failures)} 款有差异，见逐款核对.csv")
    return summary
