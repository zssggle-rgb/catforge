"""Lossless source lookup and compact model I/O for the two existing stages."""

import re
from copy import deepcopy

from analysis import packed, require


DIMENSIONS = {"S": "卖点", "A": "客群", "U": "场景", "T": "任务", "C": "关注点"}
INTERPRETATIONS = {"明": "厂家明示", "宣": "厂家宣称，实际表现待验证", "归": "依据本款原文归纳"}
PROMINENCE = {"主": "主推", "辅": "支撑或配套", "需": "需求线索"}

SPLIT_FORMAT = """
只返回紧凑 JSON。阅读全部栏目再逐项判断。pos=[定位短句,"E编号 空格分隔"]。
items 每行=[编号,短名称,"引文片段号 空格分隔","知识编号 或空串",主/辅/需,明/宣/归,说明]。
S/A/U/T/C 表示卖点/客群/场景/任务/关注点。说明一句，保留指标、宣传条件或独立的顾客利益。
edges 每行=[起点,"终点编号 空格分隔",共同适用范围短句]。只连有据的 C或T→S、U或T→C、S→P.字段；同一行的目标须同类且范围相同。
逐项考虑这三类语义关系。原文宣称的独立利益包括组合效果、配套利益，按各自证据判断。
gaps 为无直接回应的关注点编号到原因的字典。可选 slot_dispositions、relation_changes 沿用 skill 字段。若有上一版，用其编号对齐语义并审查旧关系。
"""

PROFILE_FORMAT = """
只返回紧凑 JSON；编号串用空格分隔，空串表示无引用。
claims 每行=[M编号,主或辅,"S编号串",本款承诺,顾客利益,支持范围]。每个卖点都有归属。
needs 每行=[Q编号,需求表述,"A编号串","U编号串","T编号串",适用背景,标准行列表]。
标准行=[C编号,选择标准,"改变取舍的U编号串","直接回应的S编号串",条件行列表,支持范围]。条件行=[S编号,"E或P.依据编号串",解释]。
只选已记录的直接边。程序按 S 回查所属主张及原文，S 归入多个主张时用 M编号@S编号 指定。比较条件与直接回应分别登记。
fields 每行=[B编号,名称,"Q编号串",入围理由]；drivers 每行=[D编号,B编号,Q编号,C编号,"M编号串",比较问题,适用条件,比较指标,证据状态]。
依据整款定位归并需在同一次购买中比较的问题；附加偏好保留为场内取舍。比较前提和原句未证明的效果要写明。
"""


def ids(value):
    require(isinstance(value, str), f"引用串应为文本：{value}")
    return value.split()


def apply_edits(previous, edits):
    """Apply model-selected field replacements on a copy, then validate the entire result."""
    require(isinstance(previous, dict) and isinstance(edits, list) and edits, "缺少可修订的上次输出")
    candidate = deepcopy(previous)
    for path, value in edits:
        require(isinstance(path, list) and path, "修订路径不能为空")
        parent = candidate
        for key in path[:-1]:
            parent = parent[key]
        key = path[-1]
        if isinstance(parent, list) and key == "-":
            parent.append(value)
        else:
            require(isinstance(parent, (dict, list)), "路径终点不是容器")
            if isinstance(parent, list):
                require(type(key) is int and 0 <= key < len(parent), "无效数组位置")
            parent[key] = value
    return candidate


def excerpts(slots):
    result = {}
    for ref, row in slots.items():
        pieces = [row["title"], *re.split(r"[。！？；，]", row["description"])]
        for n, snippet in enumerate(dict.fromkeys(x.strip() for x in pieces if x.strip()), 1):
            result[f"{ref}.{n}"] = (ref, snippet)
    return result


def relevant_terms(base, catalog, old):
    text = packed(base["source_slots"]).casefold() + " " + packed(base["parameters"]).casefold()
    known = set(old.get("industry_knowledge", {})) if old else set()
    selected = {}
    for key, row in catalog.items():
        labels = [row["title"], *row.get("aliases", [])]
        if key in known or any(len(label.strip()) >= 2 and label.casefold() in text for label in labels):
            selected[key] = [row["title"], row["result"], row["use"]]
    return selected


def detail_input(base, snippets, terms, old):
    result = {"sku": base["sku"], "型号": base["model"], "品牌": base["brand"],
              "栏目": {k: r["role"] for k, r in base["source_slots"].items()},
              "原句": {k: val for k, (_, val) in snippets.items()},
              "参数": {k: v["raw"] for k, v in base["parameters"].items()}, "术语": terms}
    if old:
        result["上版编号"] = {r["id"]: r["name"] for r in old["items"]}
        result["上版关系"] = [[r["from"], r["relation"], r["to"]] for r in old["relations"]]
    return result


def expand_detail(answer, snippets):
    statement, refs = answer["pos"]
    # A precise excerpt is also a valid source-column citation for positioning.
    source_refs = list(dict.fromkeys(snippets[ref][0] if ref in snippets else ref for ref in ids(refs)))
    items = []
    for key, name, quotes, knowledge, rank, origin, meaning in answer["items"]:
        evidence = [{"ref": snippets[q][0], "excerpt": snippets[q][1]} for q in ids(quotes)]
        row = {"id": key, "dimension": DIMENSIONS[key[0]], "name": name, "statement": meaning,
               "prominence": PROMINENCE[rank], "interpretation": INTERPRETATIONS[origin],
               "confidence": {"明": "原句明示", "归": "语义归纳，待审", "宣": "厂家宣传，未独立验证"}[origin],
               "evidence": evidence, "knowledge": ids(knowledge)}
        if key in answer.get("gaps", {}):
            row["未关联原因"] = answer["gaps"][key]
        items.append(row)
    edges = []
    for source, targets, scope in answer["edges"]:
        for target in ids(targets):
            if target.startswith("P."):
                relation = "关联本款参数"
            elif target.startswith("S"):
                relation = "由卖点回应"
            else:
                require(target.startswith("C"), f"关系终点无效 {target}")
                relation = "对应关注点"
            edges.append({"from": source, "relation": relation, "to": target, "scope": scope})
    return {"positioning": {"statement": statement, "evidence": source_refs}, "items": items, "relations": edges,
            "relation_changes": answer.get("relation_changes", []), "slot_dispositions": answer.get("slot_dispositions", {})}


def profile_input(detail):
    return {"sku": detail["sku"], "型号": detail["model"], "整款定位": detail["positioning"],
            "原文": {k: [r["role"], r["title"], r["description"]] for k, r in detail["source_slots"].items()},
            "参数": {k: r["raw"] for k, r in detail["parameters"].items()},
            "术语": {k: [r["title"], r["result"]] for k, r in detail["industry_knowledge"].items()},
            "条目": [[r["id"], r["name"], r["statement"], r["prominence"],
                    list(dict.fromkeys(e["ref"] for e in r["evidence"])), r["knowledge"], r.get("未关联原因", "")]
                   for r in detail["items"]],
            "关系": [[r["from"], r["to"], r["scope"]] for r in detail["relations"]]}


def expand_profile(answer, detail):
    items = {r["id"]: r for r in detail["items"]}
    product = {"本款价值主张": [], "支撑与配套卖点": [], "整款定位": detail["positioning"]["statement"]}
    owners = {}
    for key, rank, sells, promise, benefit, scope in answer["claims"]:
        bucket = {"主": "本款价值主张", "辅": "支撑与配套卖点"}[rank]
        members = ids(sells)
        product[bucket].append({"编号": key, "本款承诺": promise, "卖点明细": members,
                                "顾客利益": benefit, "支持范围": scope})
        for member in members:
            owners.setdefault(member, []).append(key)

    def reply(reference, conditions=None, note=None):
        claim, mark, sell = reference.partition("@")
        if not mark:
            sell = claim
            require(len(owners.get(sell, [])) == 1, f"{sell} 须指定所属主张 M@S")
            claim = owners[sell][0]
        result = {"编号": claim, "卖点明细": [sell], "依据作用": "直接回应",
                  "贡献": items[sell]["statement"] if note is None else note}
        if conditions is not None:
            result.update(依据作用="比较条件", 条件依据=ids(conditions))
        return result

    needs = []
    for key, name, audience, scenes, tasks, context, standards in answer["needs"]:
        criteria = []
        for concern, standard, affected, direct, conditions, scope in standards:
            replies = [reply(s) for s in ids(direct)] + [reply(*entry) for entry in conditions]
            criteria.append({"原生关注点": concern, "选择标准": standard, "改变取舍的场景": ids(affected),
                             "回应": replies, "支持范围": scope})
        needs.append({"编号": key, "需求表述": name, "目标客群": ids(audience), "使用场景": ids(scenes),
                      "用户任务": ids(tasks), "适用背景": context, "购买选择标准": criteria})
    fields = [{"编号": key, "名称": name, "入围需求编号": ids(needs_), "入围理由": reason}
              for key, name, needs_, reason in answer["fields"]]
    drivers = [{"编号": key, "候选战场编号": b, "需求编号": q, "选择标准编号": c,
                "产品依据编号": ids(m), "比较问题": question, "适用条件": condition,
                "比较指标": metric, "证据状态": evidence}
               for key, b, q, c, m, question, condition, metric, evidence in answer["drivers"]]
    return {"产品定义画像": product, "购买决策因素画像": {"客户需求": needs},
            "后续跨款分析": {"候选价值战场": fields, "候选价值驱动因素": drivers}}
