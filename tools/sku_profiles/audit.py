"""Read back a completed candidate batch and produce its three acceptance reports."""

from collections import Counter
import csv
import io
import json
import math
import statistics

from analysis import digest, index, packed, require
from compact import excerpts
from five_dimensions import BUYING_ROLES
from profile_engine import load, save, write


ROW_FIELDS = ("SKU", "品牌", "型号", "五维条目数", "关系数", "购买决策因素数", "候选价值驱动因素数",
              "模型调用次数", "累计处理秒数（含重试）", "结果SHA256")
REVIEW_FIELDS = ("SKU", "品牌", "型号", "复核原因", "主组数", "主组内容", "购买因素数")


def _verify_sku(batch, sku):
    return read_verified_sku(batch.out / sku, sku, batch.products[sku], batch.cfg, batch.manifest)


def read_profile_sources(folder, sku, product, cfg, manifest):
    """Read the saved result and verify its receipt, identity and original SKU facts."""
    record = load(folder / "执行记录.json")
    raw = (folder / "五维分析.json").read_bytes()
    result = json.loads(raw)
    require(record["state"] == "已校验" and record["original_sha256"] == digest(raw), "执行状态或结果摘要不符")
    require(record["attempts"][-1].get("result") == "ok", "缺成功调用记录")
    verify_source_identity(result,record,sku,product,cfg,manifest)
    return result, record


def verify_source_identity(result,record,sku,product,cfg,manifest):
    require(result["sku"] == record["sku"] == sku and result["model"] == product["model"]
            and result["brand"] == product["brand"], "产品身份不符")
    require(result["skill_version"] == record["skill_version"] == manifest["skill_version"]
            and result["skill_sha256"] == record["skill_sha256"] == manifest["skill_sha256"], "skill 版本不符")
    require(result["fact_snapshot"] == manifest["snapshot"] and result["category_code"] == cfg["category_code"]
            and result["project_id"] == cfg["project_id"] and result["review_status"] == "candidate",
            "事实批次、品类、项目或候选状态不符")

    slots = result["source_slots"]
    require(set(slots) == {f"E{row['slot']}" for row in product["statements"]}, "厂家栏目不符")
    for row in product["statements"]:
        ref = f"E{row['slot']}"
        actual = slots[ref]
        evidence = f"{cfg['statement_source']}:{row['row_id']}:{row['slot']}"
        require(actual.get("evidence_id") == evidence and
                all(k in actual and packed(actual[k]) == packed(v) for k, v in row.items()),
                f"厂家原文有差异 {ref}")
    params = result["parameters"]
    require(set(params) == {"P." + key for key in product["parameters"]}, "本款参数不符")
    for key, value in product["parameters"].items():
        param = params["P." + key]
        require(set(param) == {"field", "raw", "evidence_id"} and param["field"] == key
                and packed(param["raw"]) == packed(value)
                and param.get("evidence_id") == f"{cfg['parameter_source']}:{sku}:{key}", f"本款参数不符 {key}")


def verify_item_quotes(items, snippets):
    quotes = set(snippets.values())
    for item in items.values():
        require(item["evidence"] and all((e["ref"], e["excerpt"]) in quotes for e in item["evidence"]),
                f"条目原文引用不符 {item['id']}")


def read_verified_sku(folder, sku, product, cfg, manifest):
    result, record = read_profile_sources(folder, sku, product, cfg, manifest)
    snippets = excerpts(result["source_slots"])
    items = index(result["items"], "id")
    verify_item_quotes(items, snippets)
    for edge in result["relations"]:
        require(edge["from"] in items and (edge["to"] in items or edge["to"] in result["parameters"]),
                "关系端点不属于本款")
    needs = index(result["购买决策因素画像"]["购买问题"], "编号")
    for need in needs.values():
        require(need["本款角色"] in BUYING_ROLES and need["角色依据"], "购买决策因素缺角色依据")
        require(all(snippets[e["片段"]][1] == e["原文"] for e in need["角色依据"]), "角色依据与厂家原句不符")
    main_groups = [g for g in result["产品定义画像"]["产品分组"] if g["角色"] == "本款价值主张"]
    main_ids = {g["编号"] for g in main_groups}
    for driver in result["候选价值驱动因素"]:
        require(driver["客户需求"] in needs and driver["本款价值主张"] and set(driver["本款价值主张"]) <= main_ids
                and driver["直接回应卖点"] and all(items[s]["dimension"] == "卖点" for s in driver["直接回应卖点"]),
                "候选驱动因素缺有效的需求、主张或直接卖点")
    return result, record, main_groups


def _review(row, groups):
    reasons = []
    if len(groups) > 1:
        reasons.append("多个产品分组被标为本款价值主张，需核对整款主推及支撑项")
    if not groups:
        reasons.append("没有产品分组被标为本款价值主张")
    if not row["购买决策因素数"]:
        reasons.append("购买决策因素为空，需核对本款材料是否提供选购依据")
    if reasons:
        return {"SKU": row["SKU"], "品牌": row["品牌"], "型号": row["型号"], "复核原因": "；".join(reasons),
                "主组数": len(groups), "主组内容": [g["顾客利益"] for g in groups], "购买因素数": row["购买决策因素数"]}


def _csv(path, fields, rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    write(path, output.getvalue().encode("utf-8-sig"))


def audit_batch(batch):
    expected = set(batch.order)
    require({p.parent.name for p in batch.out.glob("*/五维分析.json")} == expected, "结果文件与运行名单不符")
    checked = {"已校验": len(expected)}
    require(load(batch.out / "运行汇总.json")["统计"] == checked, "运行汇总未全部校验")
    with (batch.out / "逐款覆盖表.csv").open(encoding="utf-8-sig", newline="") as file:
        coverage = list(csv.DictReader(file))
    require([r["SKU"] for r in coverage] == batch.order and all(r["执行状态"] == "已校验" for r in coverage),
            "逐款覆盖表与运行名单不符")
    rows, reviews, timings = [], [], []
    dimensions, roles, notes = Counter(), Counter(), Counter()
    for sku, entry in zip(batch.order, coverage):
        try:
            result, receipt, groups = _verify_sku(batch, sku)
            require(receipt["original_sha256"] == entry["明细SHA256"], "覆盖表摘要不符")
        except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError) as error:
            raise ValueError(f"{sku} 核验失败：{error}") from error
        needs = result["购买决策因素画像"]["购买问题"]
        items = result["items"]
        elapsed = sum(a.get("elapsed_seconds", 0) for a in receipt["attempts"])
        timings.append(elapsed)
        row = dict(zip(ROW_FIELDS, (sku, result["brand"], result["model"], len(items), len(result["relations"]),
                                    len(needs), len(result["候选价值驱动因素"]), len(receipt["attempts"]),
                                    round(elapsed, 3), receipt["original_sha256"])))
        rows.append(row)
        finding = _review(row, groups)
        if finding:
            reviews.append(finding)
        dimensions.update(i["dimension"] for i in items)
        roles.update(n["本款角色"] for n in needs)
        notes["无有效参数的SKU"] += not bool(result["parameters"])
        notes["无厂家目标客群原文的SKU"] += not any(s["kind"] == "audience_text" and (s["title"] or s["description"])
                                                  for s in result["source_slots"].values())
        notes["无候选价值驱动因素的SKU"] += not bool(result["候选价值驱动因素"])
        notes["无可单列使用场景的SKU"] += not any(i["dimension"] == "场景" for i in items)

    summary = {"版本": batch.skill_version, "规则SHA256": batch.manifest["skill_sha256"], "事实快照": batch.scope["snapshot"],
               "SKU数": len(rows), "校验状态": checked, "原文及关系核对": len(rows), "各维条目数": dimensions, "角色数": roles,
               "模型调用总次数": sum(r["模型调用次数"] for r in rows), "重试SKU数": sum(r["模型调用次数"] > 1 for r in rows),
               "单款累计调用耗时秒": {"平均": round(statistics.mean(timings), 2), "中位数": round(statistics.median(timings), 2),
                              "P95": round(sorted(timings)[math.ceil(len(timings) * .95) - 1], 2),
                              "最长": round(max(timings), 2), "小于60秒SKU数": sum(t < 60 for t in timings)},
               "需业务复核": reviews, "结果状态": "candidate", "材料与候选覆盖": notes}
    _csv(batch.out / "逐款核验.csv", ROW_FIELDS, rows)
    _csv(batch.out / "业务复核清单.csv", REVIEW_FIELDS, (dict(r, 主组内容=" / ".join(r["主组内容"])) for r in reviews))
    save(batch.out / "全量核验汇总.json", summary)
    return summary
