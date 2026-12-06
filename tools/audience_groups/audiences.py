"""Prepare or project a reviewed category audience taxonomy from saved SKU results."""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import TypedDict
from report import markdown

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/industry_graph"))
from graph import require
from industry import freeze
from publish import canonical, hash_of


class Group(TypedDict):
    code: str
    name: str
    definition: str
    boundary: str
    criterion: str
    point: str


def read(path):
    return json.loads(path.read_bytes())


def grouped(items, key):
    result = {x[key]: x for x in items}
    require(len(result) == len(items), "重复编号 " + key)
    return result


def evidence(item, slots):
    out = []
    for ev in item["evidence"]:
        slot = slots[ev["ref"]]
        quote = ev["excerpt"]
        require(quote and any(quote in (slot[f] or "") for f in ("title", "description")),
                "引文与本款厂家事实不符 " + item["id"])
        out.append(dict(ref=ev["ref"], quote=quote, evidence_id=slot["evidence_id"]))
    require(out, "缺少原文证据")
    return out


def roster(folder, profile):
    batch = read(folder / "运行清单.json")
    require(all(batch[k] == profile[k] for k in ("project_id", "category_code")), "输入品类或项目不符")
    order = batch["sku_order"]
    require(order and len(order) == len(set(order)), "名单为空或重复")
    sources, digest_rows = {}, []
    for sku in sorted(order):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", sku), "SKU 标识无效")
        directory = folder / sku
        raw = (directory / "五维分析.json").read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        d, receipt = json.loads(raw), read(directory / "执行记录.json")
        require(d["sku"] == receipt["sku"] == sku and receipt["original_sha256"] == sha
                and receipt["state"] == "已校验" and d["fact_snapshot"] == batch["snapshot"]
                and all(d[k] == batch[k] for k in ("project_id", "category_code", "skill_sha256")), "画像版本不符 " + sku)
        sources[sku] = d
        digest_rows.append([sku, sha])
    return sources, dict(project_id=batch["project_id"], category_code=batch["category_code"],
                         snapshot=batch["snapshot"], source_sha256=hash_of(digest_rows))


def extract(d):
    slots, items = d["source_slots"], grouped(d["items"], "id")
    profile = d["购买决策因素画像"]
    targets = profile["目标客群原文"]
    for ref, text in targets.items():
        require(slots[ref]["kind"] == "audience_text" and text and
                text in (slots[ref]["title"], slots[ref]["description"]), "厂家目标客群原文不符")
    audiences = []
    for key, item in items.items():
        if item["dimension"] != "客群":
            continue
        quotes = evidence(item, slots)
        target_refs = sorted({v["ref"] for v in quotes if v["ref"] in targets})
        audiences.append(dict(id=key, name=item["name"], target_refs=target_refs, evidence=quotes))
    return dict(sku=d["sku"], brand=d["brand"], model=d["model"], targets=targets, audiences=audiences)


def catalogue(pack, scope):
    for k in ("project_id", "category_code"):
        require(pack[k] == scope[k], "分类定义范围不符")
    groups: dict[str, Group] = grouped(pack["groups"], "code")
    require(0 < len(groups) <= 20 and len({g["name"] for g in groups.values()}) == len(groups), "客群名称或数量不符")
    for g in groups.values():
        require(all(g[k].strip() for k in ("code", "name", "definition", "boundary", "criterion", "point")), "缺少客群口径")
        for key in ("criterion", "point", "context", "exclude", "exclude_criterion"):
            if key in g:
                require(not re.compile(g[key], re.I).search(""), "空匹配表达式 " + g["code"])
    return groups


def direct_paths(d):
    items = grouped(d["items"], "id")
    questions = grouped(d["购买决策因素画像"]["购买问题"], "编号")
    out = defaultdict(list)
    for qid, q in questions.items():
        for aid in q["目标客群"]:
            require(items[aid]["dimension"] == "客群", "购买问题的客群引用不符")
            seen = set()
            for c in q["选择标准"]:
                cid = c["关注点"]
                require(items[cid]["dimension"] == "关注点", "选择标准引用不符")
                for sid in c["直接回应"]:
                    s = items[sid]
                    key = (qid, cid, sid)
                    require(s["dimension"] == "卖点" and key not in seen, "重复或错误的直接回应")
                    seen.add(key)
                    out[aid].append(dict(qid=qid, cid=cid, sid=sid, question=q["购买问题"],
                        factor=q["因素名称"], criterion=items[cid]["name"], standard=c["选择标准"],
                        point=s["name"], scope=c.get("支持范围", ""), quotes=evidence(s, d["source_slots"])))
    return out


def relevant(group, path):
    def matches(key, text):
        return re.search(group[key], text, re.I) is not None
    context = path["question"] + " " + path["standard"] + " " + path["point"]
    return (matches("criterion", path["criterion"]) and matches("point", path["point"])
            and ("exclude_criterion" not in group or not matches("exclude_criterion", path["criterion"]))
            and ("context" not in group or matches("context", context))
            and ("exclude" not in group or not matches("exclude", path["point"])))


def assemble(sources, compact, scope, groups, work):
    require(all(work[k] == v for k, v in scope.items()) and set(work["members"]) == set(sources),
            "语义工作单与批次摘要或名单不符")
    assignments, supports, inventory = [], [], []
    overrides = work.get("path_reviews", {})
    used = set()
    for entry in compact:
        sku = entry["sku"]
        d = sources[sku]
        choices = work["members"][sku]
        eligible = {a["id"] for a in entry["audiences"] if a["target_refs"]}
        require(set(choices) == eligible, "未逐项审阅厂家目标客群 " + sku)
        paths = direct_paths(d)
        for a in entry["audiences"]:
            aid = a["id"]
            codes = choices.get(aid, [])
            require(isinstance(codes, list) and len(codes) == len(set(codes)) and set(codes) <= groups.keys(),
                    "归属编码无效 " + sku + "/" + aid)
            ids = [d["source_slots"][ref]["evidence_id"] for ref in a["target_refs"]]
            raw = " ｜ ".join(entry["targets"][ref] for ref in a["target_refs"])
            common = dict(SKU=sku, 品牌=entry["brand"], 型号=entry["model"], 解析客群编号=aid,
                          本款解析客群=a["name"], 厂家客群原文=raw, 客群原文依据=" | ".join(ids))
            status = "厂家目标客群" if codes else ("定位较泛，保留原文" if a["target_refs"] else "功能文案等补充客群")
            inventory.append(dict(common, 处置=status, 归属编码=" ".join(codes), 解析客群证据=canonical(a["evidence"])))
            for code in codes:
                group = groups[code]
                base = dict(客群编码=code, 通用客群=group["name"], **common)
                direct = {}
                for path in paths[aid]:
                    key = "/".join([sku, aid, code, path["qid"], path["cid"], path["sid"]])
                    include = relevant(group, path)
                    why = "已有直接回应且符合该客群的比较口径"
                    if key in overrides:
                        edit = overrides[key]
                        require(isinstance(edit["include"], bool) and edit["reason"].strip(), "无效的语义复核决定")
                        include, why = edit["include"], edit["reason"]
                        used.add(key)
                    if include:
                        direct[path["sid"]] = path["point"]
                        supports.append(dict(base, 问题编号=path["qid"], 购买问题=path["question"], 关注点编号=path["cid"],
                            关注点=path["criterion"], 选择标准=path["standard"], 卖点编号=path["sid"], 本款解析卖点=path["point"],
                            厂家卖点引文=" ｜ ".join(f'{e["ref"]}〔{e["evidence_id"]}〕{e["quote"]}' for e in path["quotes"]),
                            支持范围=path["scope"], 取用依据=why))
                assignments.append(dict(base, 支撑状态="有直接卖点" if direct else "仅有客群定位，直接支撑待核",
                                        本款支撑卖点=" ｜ ".join(s + " " + name for s, name in direct.items())))
    require(used == set(overrides), "复核引用了非本款直接回应或未归属客群")
    return assignments, supports, inventory


def csv_bytes(rows, fields):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def tables(groups, assignments, supports, examples):
    require(set(examples) <= groups.keys(), "示例客群不在定义中")
    result = []
    for code, g in groups.items():
        member = [r for r in assignments if r["客群编码"] == code]
        direct = [r for r in supports if r["客群编码"] == code]
        require(member, "客群无实际 SKU " + code)
        skus = {r["SKU"] for r in member}
        supported = {r["SKU"] for r in direct}
        sample = next((r for r in direct if [r["SKU"], r["问题编号"], r["关注点编号"], r["卖点编号"]]
                       == examples.get(code)), None)
        require(code not in examples or sample is not None, "代表例不属于本组直接支撑 " + code)
        sample = sample or next(iter(direct), None)
        result.append(dict(编码=code, 通用客群=g["name"], 定义=g["definition"], 易混边界=g["boundary"],
                           关联SKU数=len(skus), 有直接卖点SKU数=len(supported), 仅定位SKU数=len(skus-supported),
                           本款卖点数=len({(r["SKU"],r["卖点编号"]) for r in direct}),
                           示例品牌=sample["品牌"] if sample else "", 示例SKU=sample["SKU"] if sample else "",
                           示例型号=sample["型号"] if sample else "", 示例选择标准=sample["选择标准"] if sample else "",
                           示例卖点=sample["卖点编号"]+" "+sample["本款解析卖点"] if sample else ""))
    result.sort(key=lambda r:(-r["关联SKU数"],r["编码"]))
    return result


def execute(action, config, bindings):
    profile, local = read(config), read(bindings)
    folder = bindings.parent / local["profiles"]
    sources, scope = roster(folder, profile)
    compact = [extract(d) for d in sources.values()]
    directory = bindings.parent / local["output"]
    if action == "prepare":
        data = dict(scope, rows=compact)
        blank = {r["sku"]:{a["id"]:None for a in r["audiences"] if a["target_refs"]} for r in compact}
        lines = [dict(SKU=r["sku"], 厂家原文=" ｜ ".join(r["targets"].values()),
                      解析客群=" ｜ ".join(a["id"]+" "+a["name"] for a in r["audiences"])) for r in compact]
        files = {"全批客群.json": canonical(data).encode(), "全批阅读.csv":csv_bytes(lines, lines[0].keys()),
                 "语义工作单模板.json":canonical(dict(scope, catalogue_sha256=None, members=blank, path_reviews={})).encode()}
        freeze(directory / "inputs" / scope["source_sha256"], files)
        return dict(scope, skus=len(sources), audience_items=sum(len(e["audiences"]) for e in compact))
    require(action == "review", "未知操作")
    pack = read(config.parent / profile["common_audiences"])
    groups = catalogue(pack, scope)
    work = read(bindings.parent / local["decisions"])
    edition = local["edition"]
    require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]*", edition) and work["catalogue_sha256"] == hash_of(pack),
            "版本名或定义摘要不符")
    assignments, supports, inventory = assemble(sources, compact, scope, groups, work)
    summary = tables(groups, assignments, supports, work.get("examples", {}))
    coverage = {r["SKU"] for r in assignments}
    member_pairs = {(r["SKU"], r["客群编码"]) for r in assignments}
    supported_pairs = {(r["SKU"], r["客群编码"]) for r in supports}
    by_sku = defaultdict(set)
    for sku, code in member_pairs:
        by_sku[sku].add(code)
    sku_rows = [dict(SKU=r["sku"], 品牌=r["brand"], 型号=r["model"], 厂家目标客群=" ｜ ".join(r["targets"].values()),
                     通用客群=" ｜ ".join(groups[c]["name"] for c in sorted(by_sku[r["sku"]])),
                     有支撑客群=" ｜ ".join(groups[c]["name"] for c in sorted(by_sku[r["sku"]]) if (r["sku"],c) in supported_pairs))
                for r in compact]
    files = {}
    support_fields = ("客群编码 通用客群 SKU 品牌 型号 解析客群编号 本款解析客群 厂家客群原文 客群原文依据 "
                      "问题编号 购买问题 关注点编号 关注点 选择标准 卖点编号 本款解析卖点 厂家卖点引文 支持范围 取用依据").split()
    for name, rows in (("通用客群候选",summary),("按款查询",sku_rows),("逐款客群归属",assignments),
                       ("直接支撑卖点",supports),("解析客群处置",inventory)):
        fields = support_fields if name == "直接支撑卖点" else list(rows[0])
        files[name+".csv"] = csv_bytes(rows, fields)
    files["客群与全部型号卖点.md"] = markdown(summary, sku_rows, assignments, supports)
    report = dict(scope, version=edition, review_status="candidate", catalogue_sha256=hash_of(pack),
        decisions_sha256=hash_of(work), program_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        skill_sha256=hashlib.sha256((ROOT/"skills/catforge-common-audiences/SKILL.md").read_bytes()).hexdigest(),
        skus=len(sources), covered_skus=len(coverage), audience_items=len(inventory), groups=len(groups),
        sku_groups=len(member_pairs), supported_sku_groups=len(supported_pairs), paths=len(supports),
        files={k:hashlib.sha256(v).hexdigest() for k,v in files.items()})
    files["核对.json"] = canonical(report).encode()
    freeze(directory / edition, files)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare","review"])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(canonical(execute(args.action, args.config, args.bindings)))
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.exit(1, str(exc) + "\n")
