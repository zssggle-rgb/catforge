"""Replay a category battlefield review from sealed fact and profile inputs."""

import argparse
import hashlib
import json
import re
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from statistics import median

from markets import band_name, compatible, cutpoints, load_facts, positive, require
from propositions import analyse, approved_links
from demand_review import ROLES, review_markets, semantic_key, validate_markets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/audience_groups"))
from audiences import csv_bytes, evidence, freeze, read, roster


LEGACY_DEFAULT_LIMIT = 20


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(cfg):
    require(cfg["spec_fields"] and cfg["channels"] and len(set(cfg["channels"])) == len(cfg["channels"]), "规格或渠道无效")
    require(2 <= cfg["median_min"] <= cfg["quartile_min"] and 0 <= cfg["boundary_gap"] <= cfg["price_gap"]
            and cfg["capacity_gap"] >= 0, "样本或可比阈值无效")
    require(cfg["round_steps"] and min(x[0] for x in cfg["round_steps"]) == 0
            and all(x[1] > 0 for x in cfg["round_steps"]), "价格取整配置无效")
    if "base_markets" in cfg:
        validate_markets(cfg)
        return
    themes = cfg["themes"]
    limit = cfg.get("battlefield_limit", LEGACY_DEFAULT_LIMIT)
    require(type(limit) is int and 0 < len(themes) <= limit, f"每个品类最多 {limit} 个候选价值战场")
    require(len({t["code"] for t in themes}) == len({t["name"].strip() for t in themes}) == len(themes),
            "同品类的价值战场编码与名称须各自唯一")
    for code, patterns in cfg.get("promise_evidence", {}).items():
        require(code in {t["code"] for t in themes} and len(patterns) == 2 and
                all(not re.compile(p).search("") for p in patterns), "主张及卖点规则无效")
    for t in themes:
        require(all(t[k] for k in ("code", "name", "outcome", "criteria", "exclude_example")), "主题定义无效")
        for key in ("question_pattern", "focus_pattern", "point_pattern"):
            if key in t:
                require(not re.compile(t[key]).search(""), "主题语义条件过宽")


def compute(sources, attrs, prices, brands, ids, links, cfg):
    channels = cfg["channels"]
    specs, capacity, themes = {}, {}, {t["code"]: t for t in cfg["themes"]}
    evidence_rows, gaps, alternatives = [], [], []
    claims, byspec = defaultdict(set), defaultdict(list)
    for sku, d in sources.items():
        values = tuple(attrs[sku].get(k, "") for k in cfg["spec_fields"])
        specs[sku] = values if all(v not in ("", "-", "未知") for v in values) else ()
        byspec[specs[sku]].append(sku)
        capacity[sku] = positive(attrs[sku].get(cfg["capacity_field"]))
        paths, missing, options = analyse(d, links, themes.values(), evidence, cfg.get("promise_evidence"))
        evidence_rows.extend(paths)
        gaps.extend(missing)
        claims[sku].update(x["主题"] for x in paths)
        for o in options:
            text = o["核心问题"] + o["选择标准"]
            if any(re.search(exp, text) for form, exp in cfg.get("alternative_forms", {}).items() if form in values):
                if o not in alternatives:
                    alternatives.append(o)
    members, calibration, markets, cells, pairs = [], [], [], [], []
    covered, boundary, peers = defaultdict(set), defaultdict(set), defaultdict(set)
    for spec, sku_list in sorted(byspec.items()):
        spec_name = " · ".join(spec) or "规格待核"
        series = [[prices[s, ch] for s in sku_list if (s, ch) in prices] for ch in channels]
        cuts = cutpoints(series, cfg) if spec else []
        qualified = bool(spec)
        broad = any(v in cfg["broad_values"] for v in spec)
        for ch, vals in zip(channels, series):
            calibration.append(dict(规格=spec_name, 渠道=ch, 名单SKU数=len(sku_list), 有价SKU数=len(vals),
                                    渠道中位价=round(median(vals), 2) if vals else "", 共用分界=" / ".join(map(str, cuts))))
            observed = sorted(s for s in sku_list if (s, ch) in prices)
            bands = {s: bisect_right(cuts, prices[s, ch]) for s in observed}
            for band in range(len(cuts) + 1):
                part = [s for s in observed if bands[s] == band]
                if part:
                    markets.append(dict(规格=spec_name, 渠道=ch, 价带=band_name(cuts, band), SKU数=len(part),
                                        最低实价=round(min(prices[s, ch] for s in part), 2),
                                        最高实价=round(max(prices[s, ch] for s in part), 2)))
            eligible = defaultdict(set)
            for a, b in combinations(observed, 2):
                common = claims[a] & claims[b]
                if not qualified or not common:
                    continue
                pa, pb = prices[a, ch], prices[b, ch]
                kind = compatible((pa, capacity[a], brands[a]), (pb, capacity[b], brands[b]), cuts, cfg, broad)
                if not kind:
                    continue
                for t in sorted(common):
                    peers[a, ch, t].add(b)
                    peers[b, ch, t].add(a)
                    if kind == "同带":
                        eligible[bands[a], t].update((a, b))
                        covered[t].update((a, b))
                    else:
                        boundary[t].update((a, b))
                    pairs.append(dict(规格=spec_name, 渠道=ch, 主题=t, 关系=kind, SKU甲=a, 品牌甲=brands[a],
                        型号甲=sources[a]["model"], 价格甲=round(pa, 2), 价带甲=band_name(cuts,bands[a]),
                        SKU乙=b, 品牌乙=brands[b], 型号乙=sources[b]["model"], 价格乙=round(pb, 2),
                        价带乙=band_name(cuts,bands[b]), 价差率=round(max(pa,pb)/min(pa,pb)-1, 5)))
            for (band, t), matched in sorted(eligible.items()):
                cells.append(dict(规格=spec_name, 渠道=ch, 价带=band_name(cuts, band), 主题=t, 购买目的=themes[t]["name"],
                                  SKU数=len(matched), 注册品牌数=len({brands[s] for s in matched}), SKU=" | ".join(sorted(matched))))
            for s in sku_list:
                for t in sorted(claims[s]) or [""]:
                    same = t and s in eligible[bands.get(s, -1), t]
                    matching = peers[s, ch, t]
                    status = ("本渠道缺有效价" if s not in bands else "规格待核" if not spec else "核心主张待核" if not t
                              else "同带有可比款" if same else "仅相邻带有可比款" if matching else "本渠道尚无可比款")
                    members.append(dict(SKU=s, 品牌=sources[s]["brand"], 注册品牌=brands[s], 型号=sources[s]["model"],
                        规格=spec_name, 额定能力=capacity[s] or "", 渠道=ch, 均价=round(prices[s,ch],2) if s in bands else "",
                        价带=band_name(cuts,bands[s]) if s in bands else "", 零售依据=ids.get((s,ch), ""), 主题=t,
                        购买目的=themes[t]["name"] if t else "", 归属=status, 可比型号编码=" | ".join(sorted(matching))))
    overview = []
    for t, theme in themes.items():
        members_t = {s for s, assigned in claims.items() if t in assigned}
        if members_t:
            overview.append(dict(主题=t, 购买目的=theme["name"], 共同结果=theme["outcome"], 主张匹配SKU数=len(members_t),
                同带可比SKU数=len(covered[t]), 仅跨带补入SKU数=len(boundary[t]-covered[t]),
                市场渠道单元数=sum(c["主题"] == t for c in cells), 易混反例=theme["exclude_example"]))
    overview.sort(key=lambda r: (-r["同带可比SKU数"], -r["主张匹配SKU数"], r["主题"]))
    catalogue, roster_rows = battlefield_catalogue(overview, members, evidence_rows)
    return {"品类价值战场": catalogue, "战场成员": roster_rows,
            "价带校准": calibration, "规格价格市场": markets, "主张主题": overview, "战场内市场明细": cells,
            "逐款归属": members, "逐对可比": pairs, "主张证据": evidence_rows, "语义缺口": gaps, "跨规格待核": alternatives}


def battlefield_catalogue(overview, observations, evidence_rows):
    """One battlefield per priority need, one member per (battlefield, SKU)."""
    by_member = defaultdict(list)
    for row in observations:
        if row["归属"] == "同带有可比款":
            by_member[row["主题"], row["SKU"]].append(row)
    proof = defaultdict(list)
    for row in evidence_rows:
        key = (row["主题"], row["SKU"])
        if key in by_member:
            proof[key].append(row)
    catalogue, members = [], []
    for theme in overview:
        code = theme["主题"]
        skus = sorted(sku for t, sku in by_member if t == code)
        require(len(skus) == theme["同带可比SKU数"], "战场成员与逐对可比记录计数不符")
        if not skus:
            continue
        for sku in skus:
            observations_sku = by_member[code, sku]
            first = observations_sku[0]
            paths = proof[code, sku]
            require(paths, "战场成员缺少本款价值主张和卖点依据")
            members.append(dict(战场编码=code, 价值战场=theme["购买目的"], SKU=sku, 品牌=first["品牌"],
                型号=first["型号"], 规格=first["规格"], 本款价值主张=" ｜ ".join(sorted({p["价值主张"] for p in paths})),
                本款直接卖点编号=" | ".join(sorted({p["直接卖点编号"] for p in paths})),
                同带比较记录=" ｜ ".join(f'{r["渠道"]} · {r["均价"]}元 · {r["价带"]}' for r in observations_sku)))
        examples = (p for sku in skus for p in proof[code, sku])
        sample = max(examples, key=lambda p: (bool(p["核心问题"]), bool(p["客群"]), bool(p["场景"])))
        catalogue.append(dict(战场编码=code, 价值战场=theme["购买目的"], 优先问题=theme["共同结果"],
            成员SKU数=len(skus), 仅相邻带补充SKU数=theme["仅跨带补入SKU数"], 代表SKU=sample["SKU"],
            代表型号=sample["型号"], 本款客群=sample["客群"], 本款场景=sample["场景"],
            本款核心购买问题=sample["核心问题"], 本款价值主张=sample["价值主张"], 易混反例=theme["易混反例"]))
    return catalogue, members


FIELDS_IF_EMPTY = {"跨规格待核": ["SKU","品牌","型号","核心问题编号","选择标准","核心问题","直接卖点编号","直接卖点"],
    "品类价值战场":["战场编码","价值战场","优先问题","成员SKU数","仅相邻带补充SKU数","代表SKU","代表型号","本款客群","本款场景","本款核心购买问题","本款价值主张","易混反例"],
    "战场成员":["战场编码","价值战场","SKU","品牌","型号","规格","本款价值主张","本款直接卖点编号","同带比较记录"],
    "语义缺口": ["SKU","品牌","型号","编号","内容","原因"], "战场内市场明细":["规格","渠道","价带","主题","购买目的","SKU数","注册品牌数","SKU"],
    "逐对可比":["规格","渠道","主题","关系","SKU甲","品牌甲","型号甲","价格甲","价带甲","SKU乙","品牌乙","型号乙","价格乙","价带乙","价差率"],
    "规格价格市场":["规格","渠道","价带","SKU数","最低实价","最高实价"], "主张主题":["主题","购买目的","共同结果","主张匹配SKU数","同带可比SKU数","仅跨带补入SKU数","市场渠道单元数","易混反例"],
    "主张证据":["SKU","品牌","型号","主题","主张编号","价值主张","核心问题编号","核心问题","标准编号","题内序号","选择标准","关注点编码","客群","场景","任务","直接卖点编号","直接卖点","厂家原文","原文依据","比较前提","支持范围"]}


def scoped_delivery(cfg, bind, path, sources, scope, attrs, prices, brands, links):
    decisions = defaultdict(lambda: defaultdict(dict))
    receipt = {}
    keys = {f["code"]:semantic_key(m,f,cfg) for m in cfg["base_markets"] for f in m["fields"]}
    work = dict(scope=scope, definitions=keys, paths=[])
    if "reviewed_paths" in bind:
        blob = path("reviewed_paths").read_bytes()
        signature = digest(blob)
        require(signature == bind.get("reviewed_paths_sha256"), "语义审阅工作单摘要不符")
        pack = json.loads(blob)
        require(pack["scope"] == scope, "语义审阅与画像批次不符")
        for r in pack["paths"]:
            s, code = r["sku"], r["field"]
            require(s in sources and code in keys and pack["definitions"].get(code)==keys[code],
                    "已审路径的型号或战场定义变化，须复核")
            key = (r["question"], r["position"], r["criterion"], r["point"])
            require(code not in decisions[s][key] and r["decision"] in ("归属","条件","不归属")
                    and r["reason"].strip() and r["evidence_id"].strip(), "重复或缺少理由和引文的已审路径")
            decisions[s][key][code] = r
            work["paths"].append(r)
        receipt["reviewed_paths_sha256"] = signature
    tables = review_markets(sources, attrs, prices, brands, links, cfg, decisions, evidence)
    rows = tables["逐款归属"]
    levels = Counter(r["最强角色"] for r in rows)
    require(sum(r["购买问题数"] for r in rows) == len(tables["逐题去向"]), "购买问题扫描不完整")
    roles = Counter(q["角色"] for q in tables["逐题去向"])
    receipt.update(review_mode="基础市场逐款购买问题", sample=len(rows), questions=sum(roles.values()),
        questions_by_role={k:roles[k] for k in ROLES}, battlefields=len(tables["品类价值战场"]),
        battlefield_limit=cfg["battlefield_limit"], battlefield_memberships=len(tables["战场成员"]),
        covered=len(rows)-levels["未归属"], core=levels[ROLES[0]], focus_only=levels[ROLES[1]],
        auxiliary_only=levels[ROLES[2]], uncovered=levels["未归属"], cross_field=sum(r["战场数"]>1 for r in rows),
        comparisons=len(tables["逐对可比"]), observed=len({s for s,ch in prices}), missing_price=len(rows)-len({s for s,ch in prices}))
    return tables, receipt, work


SCOPED_EMPTY = {
    "战场成员":"战场编码 价值战场 SKU 品牌 型号 最强角色 购买问题 直接依据",
    "逐题去向":"SKU 基础市场 问题编号 角色 购买问题 因素名称 选择标准数 战场编码 去向 价值战场",
    "逐条购买依据":"SKU 基础市场 问题编号 角色 购买问题 因素名称 题内序号 关注点编号 选择标准 通用关注点 卖点编号 直接卖点 厂家引文 原文依据 比较前提 支持范围 产品分组 客群 场景 用户任务 条件归属 战场编码 依据 去向 审阅说明 价值战场 条件战场",
    "跨场交集":"战场一 战场二 共同SKU数 两边核心 SKU 战场一名称 战场二名称",
    "逐对可比":"基础市场 渠道 SKU甲 SKU乙 价格甲 价格乙 价格关系 共同战场 共同战场名称",
}


def run(profile_path, binding_path):
    profile, bind = read(profile_path), read(binding_path)
    cfg_path = profile_path.parent / profile["market_battlefields"]
    cfg = read(cfg_path)
    validate(cfg)
    def path(key):
        return binding_path.parent / bind[key]
    require(re.fullmatch(r"[\w.-]+", bind["edition"]) and bind["edition"] not in (".", ".."), "版本名称无效")
    sources, scope = roster(path("profiles"), profile)
    require(len(sources) == profile["expected_count"], "画像数量与品类配置不符")
    attrs, prices, brands, ids, facts_sha = load_facts(path("facts"), scope, sources, cfg)
    links = approved_links(path("criteria"), scope, bind["approved_criteria_sha256"], require)
    research = read(path("research"))
    require(all(research["scope"][k] == scope[k] for k in ("category_code","project_id")), "市场研究范围不符")
    segments = {r["id"]: r for r in research["market_segments"]}
    refs = [segments[k] for k in cfg["research_segments"]]
    work = None
    if "base_markets" in cfg:
        tables, metrics, work = scoped_delivery(cfg, bind, path, sources, scope, attrs, prices, brands, links)
        metrics["program_sha256"] = digest(b"\0".join(Path(__file__).with_name(name).read_bytes() for name in
                                                     ("battlefields.py", "demand_review.py", "markets.py", "propositions.py")))
        empty = {k:v.split() for k,v in SCOPED_EMPTY.items()}
    else:
        tables = compute(sources, attrs, prices, brands, ids, links, cfg)
        rows = tables["逐款归属"]
        matched = {r["SKU"] for r in rows if r["主题"]}
        same = {r["SKU"] for r in rows if r["归属"] == "同带有可比款"}
        near = {r["SKU"] for r in rows if r["归属"] == "仅相邻带有可比款"}
        metrics = dict(sample=len(sources), specs=len({r["规格"] for r in rows}), observed=len({s for s,ch in prices}),
            missing_price=len(sources)-len({s for s,ch in prices}), propositions_matched=len(matched),
            same_band=len(same), boundary_only=len(near-same), paired=len(same|near), matched_unpaired=len(matched-(same|near)),
            themes=len(tables["主张主题"]), battlefields=len(tables["品类价值战场"]), battlefield_limit=cfg.get("battlefield_limit",LEGACY_DEFAULT_LIMIT),
            battlefield_memberships=len(tables["战场成员"]), cells=len(tables["战场内市场明细"]), comparisons=len(tables["逐对可比"]))
        empty = FIELDS_IF_EMPTY
    files = {k+".csv": csv_bytes(v, list(v[0]) if v else empty[k]) for k,v in tables.items()}
    if work is not None:
        files["语义审阅工作单.json"] = json.dumps(work, ensure_ascii=False, sort_keys=True, indent=2).encode()
    files["研究参考.json"] = json.dumps(refs, ensure_ascii=False, indent=2).encode()
    audit = dict(**scope, **metrics, version=bind["edition"], status="候选，待业务确认", period=cfg["period"],
        price_observations=len(prices), facts_sha256=facts_sha, criteria_sha256=bind["approved_criteria_sha256"],
        market_research_sha256=digest(path("research").read_bytes()), rules_sha256=digest(cfg_path.read_bytes()),
        skill_sha256=digest((ROOT/"skills/catforge-value-battlefields/SKILL.md").read_bytes()),
        files={k:digest(v) for k,v in files.items()})
    files["核对.json"] = json.dumps(audit, ensure_ascii=False, indent=2, sort_keys=True).encode()
    freeze(path("output") / bind["edition"], files)
    return {k:v for k,v in audit.items() if k not in ("files",) and not k.endswith("sha256")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.profile, args.bindings), ensure_ascii=False))
