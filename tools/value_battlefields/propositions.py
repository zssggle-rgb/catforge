"""Project primary SKU promises onto category-specific, reviewable need themes."""

import csv
import hashlib
import json
import re
from collections import defaultdict


def approved_links(folder, scope, receipt_sha, require):
    receipt = (folder / "核对.json").read_bytes()
    require(hashlib.sha256(receipt).hexdigest() == receipt_sha, "关注点批次与绑定摘要不符")
    manifest = json.loads(receipt)
    require(all(manifest[k] == v for k, v in scope.items()), "关注点与本批画像不同源")
    path = folder / "逐款归属.csv"
    require(hashlib.sha256(path.read_bytes()).hexdigest() == manifest["files"][path.name], "关注点明细摘要不符")
    rows = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            rows[(row["SKU"], row["购买问题编号"], row["关注点编号"], int(row["题内序号"]))].append(row)
    return rows


def analyse(d, links, themes, evidence, promise_rules=None):
    items = {i["id"]: i for i in d["items"]}
    mains = [m for m in d["产品定义画像"]["产品分组"] if m["角色"] == "本款价值主张"]
    base = dict(SKU=d["sku"], 品牌=d["brand"], 型号=d["model"])
    paths, gaps, alternatives = [], [], []
    seen = set()
    for q in d["购买决策因素画像"]["购买问题"]:
        if q["本款角色"] != "核心选购因素":
            continue
        qid = q["编号"]
        matched = False
        for i, c in enumerate(q["选择标准"], 1):
            cid = c["关注点"]
            for row in links.get((d["sku"], qid, cid, i), []):
                sids = json.loads(row["本次采用卖点"])
                if not set(sids) <= set(c["直接回应"]):
                    raise ValueError("引用越过选择标准的直接卖点")
                for m in mains:
                    for sid in sorted(set(sids) & set(m["卖点明细"])):
                        point = items[sid]
                        for theme in themes:
                            if row["编码"] not in theme["criteria"]:
                                continue
                            if not re.search(theme["question_pattern"], q["因素名称"] + " " + q["购买问题"]):
                                continue
                            if "focus_pattern" in theme and not re.search(theme["focus_pattern"], m["顾客利益"] + " " + q["因素名称"]):
                                continue
                            if "point_pattern" in theme and not re.search(theme["point_pattern"], point["name"]):
                                continue
                            quote = evidence(point, d["source_slots"])
                            paths.append(dict(base, 主题=theme["code"], 主张编号=m["编号"], 价值主张=m["顾客利益"],
                                认定依据="主张卖点与核心选择标准直接相连",
                                核心问题编号=qid, 核心问题=q["购买问题"], 标准编号=cid, 题内序号=i, 选择标准=c["选择标准"],
                                关注点编码=row["编码"], 客群=row["对应客群"], 场景=row["对应场景"], 任务=row["对应任务"],
                                直接卖点编号=sid, 直接卖点=point["name"], 厂家原文=" ｜ ".join(x["quote"] for x in quote),
                                原文依据=" | ".join(x["evidence_id"] for x in quote),
                                比较前提=" ".join(c.get("比较前提", [])), 支持范围=c.get("支持范围", "")))
                            seen.add(m["编号"])
                            matched = True
                        alternatives.append(dict(base, 核心问题编号=qid, 选择标准=c["选择标准"], 核心问题=q["购买问题"],
                                                 直接卖点编号=sid, 直接卖点=point["name"]))
        if not matched:
            gaps.append(dict(base, 编号=qid, 内容=q["购买问题"], 原因="核心问题尚无符合主题规则的主张与直接卖点交集"))
    # A missing decision-factor edge cannot invalidate an explicit manufacturer-backed promise.
    backed = {(x["主张编号"], x["主题"]) for x in paths}
    for m in mains:
        for code, (promise, solution) in (promise_rules or {}).items():
            if (m["编号"], code) in backed or not re.search(promise, m["顾客利益"]):
                continue
            for sid in m["卖点明细"]:
                point = items[sid]
                if not re.search(solution, point["name"]):
                    continue
                quote = evidence(point, d["source_slots"])
                paths.append(dict(base, 主题=code, 主张编号=m["编号"], 价值主张=m["顾客利益"],
                    认定依据="价值主张及本款直接卖点，核心选择标准关联待核", 核心问题编号="", 核心问题="",
                    标准编号="", 题内序号="", 选择标准="", 关注点编码="", 客群="", 场景="", 任务="",
                    直接卖点编号=sid, 直接卖点=point["name"], 厂家原文=" ｜ ".join(x["quote"] for x in quote),
                    原文依据=" | ".join(x["evidence_id"] for x in quote), 比较前提="", 支持范围="本款主张与厂家卖点"))
                seen.add(m["编号"])
        if m["编号"] not in seen:
            gaps.append(dict(base, 编号=m["编号"], 内容=m["顾客利益"], 原因="本款主张待语义复核"))
    return paths, gaps, alternatives
