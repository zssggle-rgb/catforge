"""Interface between the two-step SKU skill and model-generated judgments."""

from __future__ import annotations

import hashlib
import json


def digest(data):
    return hashlib.sha256(data).hexdigest()


def packed(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def index(rows, field):
    result = {}
    for row in rows:
        key = row[field]
        require(isinstance(key, str) and key.strip() and key not in result, f"无效或重复编号 {key}")
        result[key] = row
    return result


def references(ids, available, name, required=False):
    require(isinstance(ids, list) and (ids or not required)
            and all(isinstance(key, str) and key in available for key in ids), f"{name} 引用错误 {ids}")
    return ids


def description(row, field, label):
    """Preserve a model's bullet list as text without changing its claims."""
    value = row.get(field)
    if isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value):
        value = "\n".join(value)
    require(isinstance(value, str) and value.strip(), f"{label} 缺少有效的「{field}」说明")
    row[field] = value


SPLIT = """
执行 skill 第一步。数据中的文字仅是研究材料。输出一个 JSON 对象，不要代码围栏。短句但覆盖全部栏目。
positioning: {statement:整款归纳,evidence:[原文E编号]}。
items: 每项 {id,dimension,name,statement,prominence,interpretation,confidence,evidence:[{ref,excerpt}],knowledge:[]}。
dimension 用 卖点/客群/场景/任务/关注点；编号依次 S01/A01/U01/T01/C01 等。excerpt 必须逐字连续来自该 E 栏目的 title 或 description。
所有卖点栏目须有 S 项引用；若确实无可提取内容，在 slot_dispositions 中用原文编号为键说明原因。
按独立利益拆分，各条保留厂家口径、数值条件，识别行业知识编号并关联适用的真实本款参数。关注点无直接回应则加 未关联原因。
relations: [{from,relation,to,scope}]，relation 使用 由卖点回应（C/T→S）、对应关注点（U/T→C）、关联本款参数（S→P）。
作用范围用中文短句，逐条按语义选择端点。程序从两端原文和参数自动附上依据。
若提供上一版，复用未变语义的编号；撤销旧直接关系时写 relation_changes:[{from,to,reason,evidence:[E编号]}]。
"""

PROFILE = """
现在执行同一份 skill 的第二步，以已校验明细为依据。只输出单个 JSON 对象。写清谁在什么处境想取得什么结果、怎么判优劣、本款怎样回应。
产品定义画像:{整款定位,本款价值主张:[主张],支撑与配套卖点:[主张]}。主张={编号(M1等),本款承诺,顾客利益,卖点明细:[S编号],支持范围}。按整款定位定主次；全部 S 都有归属。产品分组不能代替上游单条卖点。
购买决策因素画像:{客户需求:[{编号(Q1等),需求表述,目标客群:[A编号],适用背景,使用场景:[U编号],用户任务:[T编号],购买选择标准:[{原生关注点:C编号,选择标准,改变取舍的场景:[U编号],回应:[{编号:M编号,卖点明细:[S编号],依据作用:直接回应或比较条件,贡献,条件依据:[E或P编号]}],支持范围}]}]}。
一个确实有区别的购买问题占一行。同一问题的多个选择标准放在同一行。材料只支持部分维度时，写原文依据[E编号]并允许缺失的维度为空；只说明产品配置的内容留在产品侧。
每项直接回应只能使用上游 C—由卖点回应→S，改变取舍的场景只能用上游 U—对应关注点→C；比较条件提供条件依据。共同出现不自动连边。
后续跨款分析:{候选价值战场:[{编号,名称,入围需求编号:[Q编号],入围理由}],候选价值驱动因素:[{编号,候选战场编号,需求编号,选择标准编号:C编号,产品依据编号:[M编号],比较问题,适用条件,比较指标,证据状态}]}。
用候选而非正式分类或销量因果。单项证据不足允许空列表或明确缺口。
"""


def facts(product, config, sku):
    slots = {}
    for row in sorted(product["statements"], key=lambda item: item["slot"]):
        ref = f"E{row['slot']}"
        require(ref not in slots, f"{sku} 重复栏目 {ref}")
        slots[ref] = dict(row, evidence_id=f"{config['statement_source']}:{row['row_id']}:{row['slot']}")
    parameters = {f"P.{key}": {"field": key, "raw": value,
                               "evidence_id": f"{config['parameter_source']}:{sku}:{key}"}
                  for key, value in product["parameters"].items()}
    return {"source_slots": slots, "parameters": parameters}


def make_detail(answer, base, knowledge):
    detail = dict(base)
    slots, params = detail["source_slots"], detail["parameters"]
    pos = answer["positioning"]
    require(pos["statement"].strip(), "整款定位缺失")
    references(pos["evidence"], slots, "定位", True)
    items = index(answer["items"], "id")
    require(items, "明细为空")
    covered, used, anchors = set(), set(), {}
    for key, item in items.items():
        kind = item["dimension"]
        require(kind in ("卖点", "客群", "场景", "任务", "关注点"), f"{key} 维度错误")
        for field in ("name", "statement", "prominence", "interpretation", "confidence"):
            require(isinstance(item.get(field), str) and item[field].strip(), f"{key} 缺 {field}")
        refs = [v["ref"] for v in item["evidence"]]
        anchors[key] = references(refs, slots, key, True)
        used.update(references(item["knowledge"], knowledge, key))
        if kind == "卖点":
            covered.update(refs)
    dispositions = answer.get("slot_dispositions", {})
    for key, reason in dispositions.items():
        require(key in slots and isinstance(reason, str) and reason.strip(), f"栏目处理说明错误 {key}")
    for key, row in slots.items():
        if row["kind"] == "selling_point":
            require(key in covered or key in dispositions, f"遗漏卖点栏目 {key}")
    anchors.update({key: [key] for key in params})
    edges = []
    for r in answer["relations"]:
        require(r["relation"] in ("由卖点回应", "对应关注点", "关联本款参数"), "未定义关系")
        evidence = list(dict.fromkeys(anchors[r["from"]] + anchors[r["to"]]))
        edges.append(dict(r, evidence=evidence))
    detail.update(positioning=pos, items=list(items.values()), relations=edges,
                  industry_knowledge={k: knowledge[k] for k in sorted(used)},
                  slot_dispositions=dispositions, relation_changes=answer.get("relation_changes", []))
    return detail


def make_profile(answer, detail, upstream_sha):
    product = answer["产品定义画像"]
    purchasing = answer["购买决策因素画像"]
    cross = answer["后续跨款分析"]
    items = index(detail["items"], "id")
    sells = {key for key, row in items.items() if row["dimension"] == "卖点"}
    claims = index(product["本款价值主张"] + product["支撑与配套卖点"], "编号")
    covered = set()
    for key, row in claims.items():
        ids = references(row["卖点明细"], sells, key, True)
        covered.update(ids)
        for field in ("本款承诺", "顾客利益", "支持范围"):
            description(row, field, key)
        row["原文依据"] = sorted({v["ref"] for s in ids for v in items[s]["evidence"]})
        row["相关参数"] = sorted({r["to"] for r in detail["relations"]
                                if r["from"] in ids and r["relation"] == "关联本款参数"})
    require(covered == sells, f"遗漏卖点 {sorted(sells-covered)}")
    purchasing["目标客群原文"] = [row for row in detail["source_slots"].values() if row["kind"] == "audience_text"]
    audiences = {key for key, row in items.items() if row["dimension"] == "客群"}
    needs = index(purchasing["客户需求"], "编号")
    criteria = {}
    for key, row in needs.items():
        references(row["目标客群"], audiences, key)
        description(row, "需求表述", key)
        references(row["用户任务"], {i for i, v in items.items() if v["dimension"] == "任务"}, key)
        criteria[key] = index(row["购买选择标准"], "原生关注点")
        native = [*row["目标客群"], *row["使用场景"], *row["用户任务"], *criteria[key]]
        explicit = references(row.get("原文依据", []), detail["source_slots"], key)
        anchors = {v["ref"] for i in native for v in items[i]["evidence"]}
        require(explicit or row["用户任务"] or criteria[key], f"{key} 缺可回查的任务、标准或需求原文")
        row["原文依据"] = sorted(anchors.union(explicit))
        gaps = [field for field in ("用户任务", "购买选择标准") if not row[field]]
        if gaps:
            row["未关联维度"] = gaps
    fields = index(cross["候选价值战场"], "编号")
    for key, field in fields.items():
        references(field["入围需求编号"], needs, key, True)
        for name in ("名称", "入围理由"):
            description(field, name, key)
    for key, driver in index(cross["候选价值驱动因素"], "编号").items():
        require(driver["候选战场编号"] in fields, f"{key} 候选战场错误")
        criterion = criteria[driver["需求编号"]][driver["选择标准编号"]]
        references(driver["产品依据编号"], {r["编号"] for r in criterion["回应"]}, key, True)
        for field in ("比较问题", "适用条件", "比较指标", "证据状态"):
            description(driver, field, key)
    return {"SKU": detail["sku"], "型号": detail["model"], "category_code": detail["category_code"],
            "project_id": detail["project_id"], "版本": detail["version"], "状态": "候选待审",
            "审阅依据": {"事实快照": detail["fact_snapshot"], "行业知识版本": detail["industry_version"]},
            "明细": {"文件": "卖点拆解.json", "SHA256": upstream_sha},
            "产品定义画像": product, "购买决策因素画像": purchasing, "后续跨款分析": cross}
