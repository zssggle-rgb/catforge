"""Review an existing original-text grouping release and project evidenced benefit candidates."""

import argparse
import csv
import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_json(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def key(row):
    return row["SKU"] + "/" + row["条目"]


def inputs(config):
    c = read_json(config)
    base = config.parent / c["coarse"]
    m = read_json(base / "manifest.json")
    require(m.get("source_kind") == "original" and m["probe"] is None, "需要完整的厂家原文粗分组")
    rows = read_csv(base / "卖点归属.csv")
    groups = read_csv(base / "粗组.csv")
    by_group = defaultdict(list)
    for row in rows:
        has_text = bool(row["原文标题"] or row["原文说明"])
        require(row["原表证据"] and bool(row["粗组"]) == has_text, "原文正文、原表证据或粗组标记不符")
        if has_text:
            by_group[row["粗组"]].append(row)
    require(len(rows) == m["item_count"] == len({key(r) for r in rows}) and
            len({r["SKU"] for r in rows}) == m["sku_count"] and
            len(groups) == len(by_group) == m["groups"], "原文批次规模不符")
    require({g["粗组"] for g in groups} == set(by_group), "粗组编号不符")
    for g in groups:
        members = by_group[g["粗组"]]
        require(len(members) == int(g["卖点数"]) and len({r["SKU"] for r in members}) == int(g["SKU数"])
                and any((r["SKU"], r["条目"]) == (g["代表SKU"], g["代表条目"]) for r in members), "粗组成员不符")
    source = [(r["SKU"], r["条目"], r["原JSON摘要"]) for r in rows]
    require(hashlib.sha256(json.dumps(source, separators=(",", ":")).encode()).hexdigest() == m["source_sha256"],
            "原文成员摘要不符")
    work = config.parent / c["output"]
    work.mkdir(parents=True, exist_ok=True)
    return c, m, rows, groups, by_group, work, digest(base / "卖点归属.csv")


def prepare(config):
    c, _, _, groups, by_group, work, stamp = inputs(config)
    limit = int(c.get("review_examples_per_group", 6))
    require(limit >= 2, "每组样本上限至少为二")
    examples = []
    for g in groups:
        members = by_group[g["粗组"]]
        rep = next(r for r in members if (r["SKU"], r["条目"]) == (g["代表SKU"], g["代表条目"]))
        ordered = sorted(members, key=lambda r: (float(r["与备选分差"] or 2), key(r)))
        picks = {key(rep): rep}
        brands = {rep["品牌"]}
        for r in ordered:
            if r["品牌"] not in brands and len(picks) < limit:
                picks[key(r)] = r
                brands.add(r["品牌"])
        for r in ordered:
            if len(picks) >= limit:
                break
            picks[key(r)] = r
        examples.extend(picks.values())
    write_csv(work / "粗组审阅样本.csv", examples[0].keys(), examples)
    return {"coarse_groups": len(groups), "examples": len(examples), "source": stamp}


def catalog(path, m, limit, *, detail_inventory=False):
    pack = read_json(path)
    require(pack["category_code"] == m["category_code"] and pack["project_id"] == m["project_id"],
            "品类定义与输入范围不符")
    cats = {d["code"]: d for d in pack["categories"]}
    require(0 < len(cats) == len(pack["categories"]) and (detail_inventory or len(cats) <= limit <= 50) and
            len({d["name"] for d in cats.values()}) == len(cats), "候选数量或重复定义不符")
    for code, d in cats.items():
        require(d["definition"] and d["contrast"] in cats and d["contrast"] != code, "定义或反例维度无效")
        d["match"] = re.compile(d["pattern"], re.I)
        require(not d["match"].search(""), "利益表达式不能匹配空串")
        d["exclude"] = re.compile(d["exclude"], re.I) if d.get("exclude") else None
        d["exclude_row"] = re.compile(d["exclude_row"], re.I) if d.get("exclude_row") else None
        d["requires_context"] = re.compile(d["requires_context"], re.I) if d.get("requires_context") else None
    return cats


def excerpt(text, start, end):
    boundaries = "，,。；;！？!?\n"
    while start and text[start-1] not in boundaries:
        start -= 1
    while end < len(text) and text[end] not in boundaries:
        end += 1
    return start, text[start:end]


def evidence(row, definition):
    if definition["requires_context"] and not definition["requires_context"].search(row["原文标题"]+"。"+row["原文说明"]):
        return None
    if definition["exclude_row"] and definition["exclude_row"].search(row["原文标题"]):
        return None
    for field in ("原文说明", "原文标题"):
        for hit in definition["match"].finditer(row[field]):
            start, quote = excerpt(row[field], *hit.span())
            if re.search(r"(?:不具备|不支持|无法提供|取消了|无此功能).{0,3}$", row[field][start:hit.start()]):
                continue
            if definition["exclude"] and definition["exclude"].search(quote):
                continue
            return field, start, quote
    return None


def apply(config):
    c, m, rows, _, _, work, stamp = inputs(config)
    if "eligible_skus" in c:
        scope = set(c["eligible_skus"])
        require(scope and len(scope)==len(c["eligible_skus"]) and scope <= {r["SKU"] for r in rows},
                "合格 SKU 名单为空、重复或超出原文范围")
        rows = [r for r in rows if r["SKU"] in scope]
    version = config.parent / c["definitions"]
    cats = catalog(version, m, c.get("max_categories", 50),detail_inventory=c.get("detail_inventory",False))
    index = {key(r): r for r in rows}
    edits = {}
    dispositions = {}
    examples = {}
    if c.get("decisions"):
        changes = read_json(config.parent / c["decisions"])
        require(changes["source"] == stamp, "复核决定属于另一批次")
        dispositions = changes.get("dispositions", {})
        examples = changes.get("examples", {})
        require(set(dispositions) <= index.keys() and all(v in ("配置或技术证据", "品牌或认证背景", "无具体购买利益", "购买利益待判")
                for v in dispositions.values()), "原文处置无效")
        require(set(examples) <= cats.keys() and set(examples.values()) <= index.keys(), "正例来源无效")
        for change in changes["decisions"]:
            pair = change["row"], change["code"]
            require(pair not in edits and pair[0] in index and pair[1] in cats, "无效或重复的复核决定")
            require(change["reason"] and change["action"] in ("add", "remove"), "复核决定无效")
            if change["action"] == "add":
                require(pair[0] not in dispositions, "同一原文不能同时指定归入和零关联")
                field, quote = change["field"], change["quote"]
                require(field in ("原文标题", "原文说明") and quote and quote in index[pair[0]][field], "复核未引用原句")
            edits[pair] = change
    linked, slots, buckets = [], [], defaultdict(list)
    classes_by_key = defaultdict(set)
    for r in rows:
        uid = key(r)
        for code, d in cats.items():
            if not r["粗组"] or uid in dispositions:
                break
            match = evidence(r, d)
            edit = edits.get((uid, code))
            if edit:
                if edit["action"] == "remove":
                    require(match, f"{uid}/{code} 待排除的命中已不存在")
                    continue
                field, quote = edit["field"], edit["quote"]
                match = field, r[field].index(quote), quote
            if not match:
                continue
            field, pos, quote = match
            record = dict(编码=code, 通用卖点=d["name"], SKU=r["SKU"], 品牌=r["品牌"], 型号=r["型号"],
                          原文编号=r["条目"], 粗组=r["粗组"], 原表证据=r["原表证据"], 原文标题=r["原文标题"],
                          字段=field, 起点=pos, 证据原句=quote, 判定方式="逐条复核" if edit else "品类表达规则",
                          判据=edit["reason"] if edit else d["definition"], 审阅状态="候选",
                          证据等级="逐条判读原文" if edit else "已审规则直接命中原文", 原JSON摘要=r["原JSON摘要"])
            linked.append(record)
            buckets[code].append(record)
            classes_by_key[uid].add(code)
        assigned = classes_by_key[uid]
        status = dispositions.get(uid, "待审原文") if r["粗组"] else "原文正文为空"
        slots.append(dict(**r, 归入项数=len(assigned), 候选编码=" ".join(sorted(assigned)),
                          状态="有原文关联" if assigned else status))
    require(set(buckets) == set(cats), "存在零关联候选，需修订定义")
    def cite(v):
        return f"{v['品牌']} {v['SKU']}/{v['原文编号']}「{v['证据原句']}」"
    table = []
    for code, d in cats.items():
        items = buckets[code]
        def rank(v):
            uid = v["SKU"] + "/" + v["原文编号"]
            return len(classes_by_key[uid]), abs(len(v["证据原句"])-23), uid
        eligible = [v for v in items if code not in examples or v["SKU"]+"/"+v["原文编号"] == examples[code]]
        require(eligible, f"{code} 正例没有该利益的原句")
        example = min(eligible, key=rank)
        other = d["contrast"]
        contrasts = [v for v in buckets[other] if code not in classes_by_key[v["SKU"]+"/"+v["原文编号"]]]
        require(contrasts, f"{code} 缺少独立反例")
        table.append(dict(编码=code, 通用卖点=d["name"], 定义=d["definition"], 关联原文数=len(items),
                          SKU数=len({r["SKU"] for r in items}), 来源粗组数=len({r["粗组"] for r in items}),
                          代表例子=cite(example), 易混反例=cite(min(contrasts, key=rank)), 反例所属=cats[other]["name"]))
    table.sort(key=lambda x: (-x["关联原文数"], x["编码"]))
    flows = Counter((r["粗组"], r["编码"]) for r in linked)
    flows.update((r["粗组"], r["状态"]) for r in slots if not r["归入项数"])
    destinations = [dict(粗组=g, 去向=c, 原文栏数=n) for (g,c),n in sorted(flows.items())]
    counts = Counter(r["归入项数"] for r in slots)
    receipt = dict(status="candidate", project_id=m["project_id"], category_code=m["category_code"],
                   version=c["version"], snapshot=m["snapshot"], source_sha256=stamp,
                   definitions_sha256=digest(version), decisions_sha256=digest(config.parent/c["decisions"]) if c.get("decisions") else None,
                   groups=len({r["粗组"] for r in rows if r["粗组"]}), slots=len(slots), skus=len({r["SKU"] for r in rows}), categories=len(table),
                   links=len(linked), unlinked=counts[0], statuses=dict(Counter(r["状态"] for r in slots)),
                   distribution=dict(sorted(counts.items())))
    receipt["program_sha256"] = digest(Path(__file__))
    with tempfile.TemporaryDirectory(dir=work) as temp:
        stage = Path(temp)
        for name, values in (("卖点候选表.csv", table), ("原文关联.csv", linked), ("逐栏核对.csv", slots),
                             ("粗组去向.csv", destinations)):
            write_csv(stage / name, values[0].keys(), values)
        receipt["files"] = {p.name: digest(p) for p in sorted(stage.iterdir())}
        (stage/"核对.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n")
        with (work/".review.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            (work/"核对.json").unlink(missing_ok=True)
            for name in [*receipt["files"], "核对.json"]:
                os.replace(stage/name, work/name)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "apply"])
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps((prepare if args.action == "prepare" else apply)(args.config), ensure_ascii=False))
