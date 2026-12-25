"""Market-scoped candidate membership from reviewed SKU decision factors."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from itertools import combinations
from typing import TypedDict

if __package__:
    from .markets import compatible, cutpoints, positive, require
else:
    from markets import compatible, cutpoints, positive, require


ROLES = ("核心选购因素", "重点比较因素", "辅助考虑因素")


class NeedRule(TypedDict, total=False):
    codes: list[str]
    criterion: str
    point: str
    question: str
    exclude_point: str


def matches_need(rule: NeedRule, adopted: set, standard: str, name: str, question: str) -> bool:
    return bool(
        adopted.intersection(rule["codes"])
        and re.search(rule["criterion"], standard, re.I)
        and re.search(rule["point"], name, re.I)
        and (not rule.get("question") or re.search(rule["question"], question, re.I))
        and (not rule.get("exclude_point") or not re.search(rule["exclude_point"], name, re.I))
    )


def validate_markets(cfg):
    rules = cfg["needs"]
    require(rules and cfg["base_markets"], "缺少基础市场或购买理由规则")
    for name, rule in rules.items():
        require(
            rule.get("codes") and rule.get("criterion") and rule.get("point"), "购买理由规则不完整 " + name
        )
        for key in ("question", "criterion", "point", "exclude_point"):
            if key in rule:
                require(not re.compile(rule[key]).search(""), "购买理由规则匹配空文本 " + name)
    if cfg.get("conditional_point"):
        require(not re.compile(cfg["conditional_point"]).search(""), "选配规则匹配空文本")
    codes, names, specs, market_names = set(), set(), set(), set()
    for market in cfg["base_markets"]:
        name = market["name"].strip()
        require(
            name and name not in market_names and market["specs"] and market["fields"], "基础市场重复或为空"
        )
        market_names.add(name)
        local_codes = {f["code"] for f in market["fields"]}
        suppressed = {s for f in market["fields"] for s in f.get("prefer_over", [])}
        for spec in market["specs"]:
            spec = tuple(spec)
            require(
                len(spec) == len(cfg["spec_fields"]) and all(spec) and spec not in specs,
                "基础市场规格重叠或无效",
            )
            specs.add(spec)
        for field in market["fields"]:
            code, title, needs = field["code"], field["name"].strip(), field["needs"]
            require(
                code and code not in codes and title and (name, title) not in names,
                "战场编码或市场内名称不唯一",
            )
            require(
                needs
                and len(set(needs)) == len(needs)
                and set(needs) <= rules.keys()
                and field["outcome"].strip(),
                "战场购买理由或定义无效",
            )
            require(field.get("needs_match", "all") in ("all", "any"), "未知的战场购买理由匹配方式")
            if "context" in field:
                require(not re.compile(field["context"]).search(""), "战场情境匹配空文本")
            if field.get("prefer_over"):
                require(
                    code not in suppressed and set(field["prefer_over"]) <= local_codes,
                    "战场优先关系越界或成链",
                )
            codes.add(code)
            names.add((name, title))
    limit = cfg["battlefield_limit"]
    require(type(limit) is int and 0 < len(codes) <= limit, "候选战场超出品类配置数量")


def semantic_key(market, field, cfg):
    """Renaming a field preserves decisions. A changed scope or need requires review."""
    related = [
        f for f in market["fields"] if f["code"] == field["code"] or field["code"] in f.get("prefer_over", [])
    ]
    values = [
        cfg["spec_fields"],
        market["specs"],
        cfg.get("conditional_point", ""),
        [
            [
                f["code"],
                f["outcome"],
                f.get("context"),
                *([f["needs_match"]] if "needs_match" in f else []),
                f.get("prefer_over", []),
                {k: cfg["needs"][k] for k in f["needs"]},
            ]
            for f in related
        ],
    ]
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def route_question(doc, q, market, cfg, links, checked, evidence, points):
    sku = doc["sku"]
    qid = q["编号"]
    question = q["因素名称"] + " " + q["购买问题"]
    fields = market["fields"] if market else []
    rules = {k: cfg["needs"][k] for f in fields for k in f["needs"]}
    rows, hits = [], defaultdict(list)
    for idx, standard in enumerate(q["选择标准"], 1):
        cid = standard["关注点"]
        text = points.get(cid, {}).get("name", "") + " " + standard["选择标准"]
        source = links.get((sku, qid, cid, idx), [])
        adopted = defaultdict(set)
        for link in source:
            sids = json.loads(link["本次采用卖点"])
            require(set(sids) <= set(standard["直接回应"]), "通用关注点引用越过本题直接卖点")
            for sid in sids:
                adopted[sid].add(link["编码"])
        require(len(standard["直接回应"]) == len(set(standard["直接回应"])), "同一标准重复引用直接卖点")
        for sid in standard["直接回应"] or [""]:
            point = points[sid] if sid else {}
            require(not sid or point.get("dimension", "卖点") == "卖点", "直接回应引用了其他维度")
            name = point.get("name", "")
            quotes = evidence(point, doc["source_slots"]) if sid else []
            conditional = bool(
                sid
                and cfg.get("conditional_point")
                and re.search(
                    cfg["conditional_point"], question + " " + name + " " + point.get("statement", ""), re.I
                )
            )
            row = dict(
                SKU=sku,
                基础市场=market["name"] if market else "",
                问题编号=qid,
                角色=q["本款角色"],
                购买问题=q["购买问题"],
                因素名称=q["因素名称"],
                题内序号=idx,
                关注点编号=cid,
                选择标准=standard["选择标准"],
                通用关注点=" | ".join(sorted(adopted[sid])),
                卖点编号=sid,
                直接卖点=name,
                厂家引文=" ｜ ".join(e["quote"] for e in quotes),
                原文依据=" | ".join(dict.fromkeys(e["evidence_id"] for e in quotes)),
                比较前提=" | ".join(standard.get("比较前提", [])),
                支持范围=standard.get("支持范围", ""),
                产品分组=" | ".join(standard.get("产品分组", [])),
                客群=" | ".join(q.get("目标客群", [])),
                场景=" | ".join(q.get("使用场景", [])),
                用户任务=" | ".join(q.get("用户任务", [])),
                条件归属="",
                战场编码="",
                依据="",
                去向="",
            )
            rows.append(row)
            if not sid:
                continue
            for key, rule in rules.items():
                if matches_need(rule, adopted[sid], text, name, question):
                    hits[key].append((len(rows) - 1, conditional))
    return finish_question(rows, hits, fields, question, qid, checked)


def finish_question(rows, hits, fields, question, qid, checked):
    auto, optional, approved = defaultdict(set), defaultdict(set), defaultdict(set)
    decisions = {}
    used = set()
    field_codes = {f["code"] for f in fields}
    for pos, row in enumerate(rows):
        key = (qid, row["题内序号"], row["关注点编号"], row["卖点编号"])
        reviews = checked.get(key, {})
        row["审阅说明"] = " ｜ ".join(code + " " + item["reason"] for code, item in reviews.items())
        for code, item in reviews.items():
            require(code in field_codes and row["原文依据"], "已审路径超出本市场或缺直接卖点")
            require(item["evidence_id"] in row["原文依据"].split(" | "), "审阅引文没有指向本条卖点")
            decisions[pos, code] = item["decision"]
            used.add((*key, code))
            if item["decision"] == "归属":
                approved[pos].add(code)
            elif item["decision"] == "条件":
                optional[pos].add(code)
    for field in fields:
        code = field["code"]
        eligible = {}
        for need in field["needs"]:
            eligible[need] = [
                (pos, decisions.get((pos, code)) == "条件" if (pos, code) in decisions else cond)
                for pos, cond in hits[need]
                if decisions.get((pos, code)) != "不归属"
            ]
        if field.get("needs_match") == "any":
            eligible = {need: rows for need, rows in eligible.items() if rows}
        if not eligible or not all(eligible.values()):
            continue
        context = " ".join(
            [question] + [rows[pos]["选择标准"] for group in eligible.values() for pos, _ in group]
        )
        if not re.search(field.get("context", ""), context, re.I):
            continue
        unconditional = field.get("needs_match") == "any" or all(
            any(not cond for _, cond in group) for group in eligible.values()
        )
        for group in eligible.values():
            for pos, cond in group:
                if (pos, code) not in decisions:
                    (auto if unconditional and not cond else optional)[pos].add(code)
    active = set().union(*auto.values(), *approved.values())
    preferred = {s for field in fields if field["code"] in active for s in field.get("prefer_over", [])}
    for pos, row in enumerate(rows):
        auto[pos].difference_update(preferred)
        optional[pos].difference_update(preferred)
        row["战场编码"] = " | ".join(sorted(auto[pos] | approved[pos]))
        row["条件归属"] = " | ".join(sorted(optional[pos]))
        row["依据"] = " ｜ ".join(
            filter(
                None,
                (
                    "已审核路径 " + ",".join(sorted(approved[pos])) if approved[pos] else "",
                    "规则候选 " + ",".join(sorted(auto[pos])) if auto[pos] else "",
                ),
            )
        )
        row["去向"] = (
            "有据归属"
            if row["战场编码"]
            else "选配或条件待核"
            if row["条件归属"]
            else "规格待核"
            if not row["基础市场"]
            else "缺直接卖点"
            if not row["卖点编号"]
            else "未归入本市场目录"
        )
    return rows, used


def review_markets(sources, attrs, prices, brands, links, cfg, decisions, evidence):
    byspec = {tuple(s): m for m in cfg["base_markets"] for s in m["specs"]}
    fields = {f["code"]: (m["name"], f) for m in cfg["base_markets"] for f in m["fields"]}
    sku_market, members, roles_by_sku = {}, defaultdict(dict), {}
    reasons, questions, inventory, assignments, overlaps, comparisons = [], [], [], [], [], []
    for sku, doc in sorted(sources.items()):
        spec = tuple(attrs[sku].get(k, "") for k in cfg["spec_fields"])
        market = byspec.get(spec)
        market_name = market["name"] if market else ""
        sku_market[sku] = market_name
        checked = decisions.get(sku, {})
        used, found = set(), defaultdict(list)
        qlist = doc["购买决策因素画像"]["购买问题"]
        points = {i["id"]: i for i in doc["items"]}
        require(len(points) == len(doc["items"]), "本款画像编号重复")
        require(len(qlist) == len({q["编号"] for q in qlist}), "本款购买问题编号重复")
        for q in qlist:
            require(q["本款角色"] in ROLES, "未识别的购买问题角色")
            rows, used_q = route_question(doc, q, market, cfg, links, checked, evidence, points)
            used.update(used_q)
            reasons.extend(rows)
            codes = set()
            for row in rows:
                for code in filter(None, row["战场编码"].split(" | ")):
                    found[code].append(row)
                    codes.add(code)
            questions.append(
                dict(
                    SKU=sku,
                    基础市场=market_name,
                    问题编号=q["编号"],
                    角色=q["本款角色"],
                    购买问题=q["购买问题"],
                    因素名称=q["因素名称"],
                    选择标准数=len(q["选择标准"]),
                    战场编码=" | ".join(sorted(codes)),
                    去向="有据归属"
                    if codes
                    else "；".join(sorted({r["去向"] for r in rows})) or "缺选择标准",
                )
            )
        expected = {(*key, code) for key, values in checked.items() for code in values}
        require(used == expected, "已审路径失效或不在原画像中 " + sku)
        strongest = {}
        for code, paths in sorted(found.items()):
            role = min((r["角色"] for r in paths), key=ROLES.index)
            strongest[code] = role
            members[code][sku] = role
            assignments.append(
                dict(
                    战场编码=code,
                    价值战场=market_name + " · " + fields[code][1]["name"],
                    SKU=sku,
                    品牌=doc["brand"],
                    型号=doc["model"],
                    最强角色=role,
                    购买问题=" | ".join(dict.fromkeys(r["问题编号"] + " " + r["角色"] for r in paths)),
                    直接依据=" | ".join(
                        dict.fromkeys(
                            "/".join((r["问题编号"], r["关注点编号"], r["卖点编号"])) for r in paths
                        )
                    ),
                )
            )
        roles_by_sku[sku] = strongest
        inventory.append(
            dict(
                SKU=sku,
                品牌=doc["brand"],
                型号=doc["model"],
                基础市场=market_name,
                购买问题数=len(qlist),
                战场数=len(found),
                核心战场数=sum(v == ROLES[0] for v in strongest.values()),
                最强角色=min(strongest.values(), key=ROLES.index) if strongest else "未归属",
                战场编码=" | ".join(sorted(found)),
                状态="已扫描" if market else "规格待核",
            )
        )
    catalog = []
    for code, (market_name, field) in fields.items():
        counts = Counter(members[code].values())
        catalog.append(
            dict(
                战场编码=code,
                价值战场=market_name + " · " + field["name"],
                基础市场=market_name,
                优先问题=field["outcome"],
                成员SKU数=len(members[code]),
                其中跨场=sum(len(roles_by_sku[s]) > 1 for s in members[code]),
                核心=counts[ROLES[0]],
                重点=counts[ROLES[1]],
                辅助=counts[ROLES[2]],
            )
        )
    for a, b in combinations(fields, 2):
        common = members[a].keys() & members[b].keys()
        if common:
            overlaps.append(
                dict(
                    战场一=a,
                    战场二=b,
                    共同SKU数=len(common),
                    两边核心=sum(members[a][s] == members[b][s] == ROLES[0] for s in common),
                    SKU=" | ".join(sorted(common)),
                )
            )
    for market in cfg["base_markets"]:
        skus = sorted(s for s, m in sku_market.items() if m == market["name"])
        channels = cfg["channels"]
        cuts = cutpoints([[prices[s, ch] for s in skus if (s, ch) in prices] for ch in channels], cfg)
        for ch in channels:
            for a, b in combinations([s for s in skus if (s, ch) in prices], 2):
                common = roles_by_sku[a].keys() & roles_by_sku[b].keys()
                if not common:
                    continue
                broad = any(
                    attrs[s].get(k) in cfg["broad_values"] for s in (a, b) for k in cfg["spec_fields"]
                )

                def inputs(s):
                    return prices[s, ch], positive(attrs[s].get(cfg["capacity_field"])), brands[s]

                relation = compatible(inputs(a), inputs(b), cuts, cfg, broad)
                if relation:
                    comparisons.append(
                        dict(
                            基础市场=market["name"],
                            渠道=ch,
                            SKU甲=a,
                            SKU乙=b,
                            价格甲=round(prices[a, ch], 2),
                            价格乙=round(prices[b, ch], 2),
                            价格关系=relation,
                            共同战场=" | ".join(sorted(common)),
                        )
                    )
    require(
        sum(len(v) for v in members.values()) == sum(r["战场数"] for r in inventory) == len(assignments),
        "战场正反向数量不符",
    )
    labels = {r["战场编码"]: r["价值战场"] for r in catalog}
    for rows, source, display in (
        (inventory, "战场编码", "价值战场"),
        (questions, "战场编码", "价值战场"),
        (reasons, "战场编码", "价值战场"),
        (reasons, "条件归属", "条件战场"),
        (overlaps, "战场一", "战场一名称"),
        (overlaps, "战场二", "战场二名称"),
        (comparisons, "共同战场", "共同战场名称"),
    ):
        for row in rows:
            row[display] = " ｜ ".join(labels[code] for code in row[source].split(" | ") if code)
    return {
        "品类价值战场": catalog,
        "战场成员": assignments,
        "逐款归属": inventory,
        "逐题去向": questions,
        "逐条购买依据": reasons,
        "跨场交集": overlaps,
        "逐对可比": comparisons,
    }
