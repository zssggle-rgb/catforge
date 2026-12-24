"""核验单款拆解，以及下游画像实际引用的直接关系。仅依赖 Python 标准库。"""

import argparse
import hashlib
import json
from pathlib import Path


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _rows(value, label):
    _require(isinstance(value, list), f"{label} 应为列表")
    return value


def _index(rows, key):
    result = {}
    for row in _rows(rows, key):
        ident = row[key]
        _require(isinstance(ident, str) and ident.strip(), f"{key} 缺少有效编号")
        _require(ident not in result, f"重复编号 {ident}")
        result[ident] = row
    return result


def _split_edges(detail, items):
    slots = detail["source_slots"]
    parameters = detail["parameters"]
    kinds = {key: row["dimension"] for key, row in items.items()}
    allowed = {
        "由卖点回应": ({"任务", "关注点"}, "卖点"),
        "关联本款参数": ({"卖点"}, "参数"),
    }
    _require(not (items.keys() & parameters.keys()), "参数和原生项编号冲突")
    kinds.update(dict.fromkeys(parameters, "参数"))
    evidence = {}
    for key, row in items.items():
        refs = _rows(row["evidence"], f"{key} 证据")
        _require(refs, f"{key} 缺原文证据")
        for ref in refs:
            slot = slots[ref["ref"]]
            quote = ref["excerpt"]
            _require(isinstance(quote, str) and quote.strip() and
                     any(quote in slot[field] for field in ("title", "description")),
                     f"{key} 引文与原文 {ref['ref']} 不符")
        evidence[key] = {ref["ref"] for ref in refs}
    edges = set()
    for r in _rows(detail["relations"], "relations"):
        start, kind, end = r["from"], r["relation"], r["to"]
        _require(start in kinds and end in kinds, f"关系含未知端点 {start} → {end}")
        refs = set(_rows(r["evidence"], f"{start} → {end} 证据"))
        _require(refs and refs <= slots.keys() | parameters.keys(), f"{start} → {end} 缺有效证据")
        if kind in allowed:
            source_types, target_type = allowed[kind]
            _require(kinds[start] in source_types and kinds[end] == target_type,
                     f"{start} → {end} 的关系方向或对象类型错误")
            _require(refs & evidence[start] and refs & evidence.get(end, {end}),
                     f"{start} → {end} 证据未覆盖两端")
            _require(isinstance(r.get("scope"), str) and r["scope"].strip(),
                     f"{start} → {end} 缺适用范围")
        elif kind == "对应关注点":
            _require(kinds[start] in ("场景", "任务") and kinds[end] == "关注点",
                     f"{start} → {end} 的关系方向或对象类型错误")
            if kinds[start] == "场景":
                _require(refs & evidence[start] and refs & evidence[end] and
                         isinstance(r.get("scope"), str) and r["scope"].strip(),
                         f"{start} → {end} 缺少场景、标准的依据或适用范围")
        edges.add((start, kind, end))
    return edges


def _profile_edges(profile, detail, items, edges, digest):
    _require(profile["明细"]["SHA256"] == digest, "画像引用的上游摘要不符")
    for upper, lower in (("SKU", "sku"), ("category_code", "category_code"), ("project_id", "project_id")):
        _require(profile[upper] == detail[lower], f"画像与明细的 {upper} 不符")
    _require(profile["审阅依据"]["事实快照"] == detail["fact_snapshot"], "画像与明细的事实快照不符")
    product = profile["产品定义画像"]
    claims = _index(product["本款价值主张"] + product["支撑与配套卖点"], "编号")
    for mid, claim in claims.items():
        ids = _rows(claim["卖点明细"], f"{mid} 卖点明细")
        _require(ids and all(items[s]["dimension"] == "卖点" for s in ids), f"{mid} 缺可回查的拆解卖点")
    needs = _index(profile["购买决策因素画像"]["客户需求"], "编号")
    for qid, need in needs.items():
        scenes = set(_rows(need["使用场景"], f"{qid} 使用场景"))
        tasks = set(_rows(need["用户任务"], f"{qid} 用户任务"))
        _require(all(items[s]["dimension"] == "场景" for s in scenes), f"{qid} 场景编号错误")
        _require(all(items[t]["dimension"] == "任务" for t in tasks), f"{qid} 任务编号错误")
        for c in _rows(need["购买选择标准"], f"{qid} 购买选择标准"):
            cid = c["原生关注点"]
            _require(items[cid]["dimension"] == "关注点", f"{qid} 的关注点编号错误")
            applicable = set(_rows(c["改变取舍的场景"], f"{qid}/{cid} 场景"))
            _require(applicable <= scenes, f"{qid}/{cid} 引用了需求以外的场景")
            for scene in applicable:
                _require((scene, "对应关注点", cid) in edges, f"{qid} 缺场景直连 {scene} → {cid}")
            replies = _rows(c["回应"], f"{qid}/{cid} 回应")
            has_direct = False
            for reply in replies:
                mid = reply["编号"]
                role = reply["依据作用"]
                _require(role in ("直接回应", "比较条件"), f"{qid}/{cid} 依据作用无效")
                refs = _rows(reply["卖点明细"], f"{qid}/{mid} 卖点明细")
                _require(refs and set(refs) <= set(claims[mid]["卖点明细"]), f"{qid}/{mid} 卖点不属于该产品主张")
                for sell in refs:
                    if role == "直接回应":
                        _require((cid, "由卖点回应", sell) in edges, f"{qid} 缺关注点直连 {cid} → {sell}")
                        has_direct = True
                    else:
                        evidence = set(_rows(reply["条件依据"], f"{qid} 比较条件依据"))
                        source = {ref["ref"] for ref in items[sell]["evidence"]}
                        source.update(end for start, rel, end in edges
                                      if start == sell and rel == "关联本款参数")
                        _require(evidence <= detail["source_slots"].keys() | detail["parameters"].keys()
                                 and evidence & source, f"{qid} 的比较条件 {sell} 缺本款依据")
            _require(has_direct or (items[cid].get("未关联原因") and c.get("支持范围")),
                     f"{qid}/{cid} 缺直接回应或已记录的证据缺口")


def _review_previous(previous, detail, items, edges):
    for key in ("sku", "model"):
        _require(previous[key] == detail[key], f"对照版本的 {key} 不符")
    for new, old in (("category_code", "category"), ("project_id", "project")):
        _require(previous.get(new, previous.get(old)) == detail[new], f"对照版本的 {new} 不符")
    old_items = _index(previous["items"], "id")
    kinds = {"关注点": "由卖点回应", "场景": "对应关注点"}
    old = {(r["from"], r["relation"], r["to"]) for r in previous["relations"]
           if r["from"] in old_items and r["relation"] == kinds.get(old_items[r["from"]]["dimension"])}
    removed = old - edges
    notes = {(n["from"], n["to"]): n for n in detail.get("relation_changes", [])}
    for start, _, end in sorted(removed):
        note = notes.get((start, end), {})
        refs = set(_rows(note.get("evidence", []), "撤销依据"))
        reason = note.get("reason")
        anchors = {v["ref"] for k in (start, end) for bundle in (old_items, items)
                   if k in bundle for v in bundle[k]["evidence"]}
        _require(isinstance(reason, str) and reason.strip() and refs & anchors and
                 refs <= previous["source_slots"].keys() | detail["source_slots"].keys(),
                 f"旧直连 {start} → {end} 消失且缺少撤销依据")
    return len(removed)


def check(detail_path: Path, profile_path: Path | None = None, previous_path: Path | None = None) -> dict:
    """返回覆盖数；未知引用、缺失关系和错用上游时抛出错误。"""
    raw = detail_path.read_bytes()
    detail = json.loads(raw)
    items = _index(detail["items"], "id")
    edges = _split_edges(detail, items)
    concerns = {key for key, row in items.items() if row["dimension"] == "关注点"}
    direct = {(a, b) for a, r, b in edges if a in concerns and r == "由卖点回应"}
    covered = {a for a, _ in direct}
    gaps = concerns - covered
    missing = [c for c in sorted(gaps) if not isinstance(items[c].get("未关联原因"), str)
               or not items[c]["未关联原因"].strip()]
    _require(not missing, "关注点缺少卖点直连及证据缺口说明：" + "、".join(missing))
    _require(not any(items[c].get("未关联原因") for c in covered), "同一关注点同时记录了直接回应和无关联原因")
    digest = hashlib.sha256(raw).hexdigest()
    if profile_path is not None:
        profile = json.loads(profile_path.read_bytes())
        _profile_edges(profile, detail, items, edges, digest)
    removed = None
    if previous_path is not None:
        removed = _review_previous(json.loads(previous_path.read_bytes()), detail, items, edges)
    return {"SKU": detail["sku"], "明细SHA256": digest, "关注点": len(concerns),
            "已直连关注点": len(covered), "关注点到卖点的直连": len(direct),
            "只有原文关切而缺本款回应": sorted(gaps), "已核对画像": profile_path is not None,
            "对照版本中有据撤销的直连": removed}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("detail", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args(argv)
    try:
        receipt = check(args.detail, args.profile, args.previous)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(1, f"校验失败：{error}\n")
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
