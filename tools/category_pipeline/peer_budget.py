"""Audit supplemental competitors against the whole authorised pool, without changing ballots."""
from dataclasses import dataclass
from math import log
import re

from peer_board import ADJACENT, Review, ratio


@dataclass(frozen=True)
class Option:
    sku: str
    price: float
    scale: float
    weeks: int
    shared: int
    link: dict | None
    caveat: str
    cost: float


def _intro(review, sku):
    return " ".join(t for ref, t in review.data["passages"].get(sku, {}).items()
                    if ref.split(".")[0] in ("E1", "E2"))


def _pressure(review, k, j):
    try:
        a, b = (float(review.facets[x]["P.max_pressure"]) for x in (k, j))
    except (KeyError, ValueError, TypeError):
        return None
    return ratio(a, b) if a > 0 and b > 0 else None


def _reference(review, sku, pattern):
    return next((r for r, text in review.data["passages"].get(sku, {}).items()
                 if re.search(pattern, text, re.I)), None)


def _small_load(review, k, j):
    a, b = review.products[k], review.products[j]
    if max(a.scale, b.scale) > 2 or "壁挂" in a.form + b.form:
        return None
    if all("多筒或组合" in p.form and "洗烘" in p.form for p in (a, b)):
        refs = [_reference(review, s, "双[舱筒桶].*(分区|独立).*洗烘") for s in (k, j)]
        if all(refs) and ratio(a.scale, b.scale) <= 2:
            return dict(use="双筒独立分区洗烘", refs=refs)
    if "微型专洗" == a.use == b.use and "多筒" not in a.form and "多筒" in b.form:
        # Compare one chamber only with explicit per-chamber evidence. Keep the original kg.
        single = _reference(review, k, "内衣|贴身")
        for ref, text in review.data["passages"].get(j, {}).items():
            match = re.search(r"(?:双|各)\s*(\d+(?:\.\d+)?)\s*kg", text, re.I)
            if single and match and 0 < float(match[1]) * 2 == b.scale:
                if ratio(a.scale, float(match[1])) <= 1.7 and "洗烘" in a.form and "洗烘" in b.form:
                    return dict(use="小件隔离洗烘", refs=[single, ref])
    return None


def _storage(review, k, j, scale):
    a, b = review.products[k], review.products[j]
    link = review.adjacent(k, j)
    if link and link["use"] == "商用冻储":
        if not all(_reference(review, s, "冻透|深冷|速冻|深冻|冷冻室|零下|[-−]\\d+℃") for s in (k, j)):
            return None
    if scale <= 2 and {a.use, b.use} == {"酒柜", "冰吧"}:
        refs = [_reference(review, s, ADJACENT["FREEZER"]["酒饮分储"]) for s in (k, j)]
        for pattern, use in (("饮品|饮料|冷饮", "酒饮分储"), ("茶叶|储茶|茶饮", "茶酒分储")):
            dual = [_reference(review, s, pattern) for s in (k, j)]
            if all(refs) and all(dual):
                return dict(use=use, refs=refs, secondary=dual)
    return link


def _cabinet(review, k, j):
    def widths(sku):
        return {m[1]: ref for ref, text in review.data["passages"].get(sku, {}).items()
                for m in re.finditer(r"(?<![\d-])([67]\d{2})mm(?:紧凑|小尺寸|窄身|迷你|小机身)", text, re.I)}
    left, right = widths(k), widths(j)
    common = left.keys() & right.keys()
    if len(common) == 1:
        width = next(iter(common))
        return dict(use=f"{width}mm窄位厨房换新", refs=[left[width], right[width]])


def _fit(review, k, j, scale, joint):
    """Distinguish an invalid comparison from a qualified alternative."""
    a, b = review.products[k], review.products[j]
    code = review.code
    if code == "RANGE_HOOD":
        pressure = _pressure(review, k, j)
        if re.search("套装|件套|烟灶组合", _intro(review, j)):
            return None, "", "套装与单机口径未核实"
        if a.form != b.form:
            cabinet = _cabinet(review, k, j)
            if cabinet and pressure and pressure <= 1.6 and scale <= 1.6:
                return cabinet, "仅安装宽度接近，吸烟方式、风量及静压不同", ""
            if not joint or not pressure or pressure > 1.25 or scale > 1.25:
                return None, "", "跨烟机形态缺少共同主打或风量静压不符"
            return dict(use="相近风量及静压的吸排方案", refs=["P.max_pressure"] * 2), "须核橱柜与安装尺寸", ""
        if pressure and pressure > 1.5:
            return None, "", "最大静压差距过大"
        if scale > 1.30 and pressure and pressure <= 1.20 and a.features & b.features:
            return None, "同形态静压接近，风量不等同", ""
    if code == "WASHER" and (a.use != b.use or scale > 1.45 or a.form != b.form):
        link = _small_load(review, k, j)
        if link:
            return link, "按小件洗烘场景比较，整机容量不等同", ""
    if a.use != b.use:
        link = _storage(review, k, j, scale) if code == "FREEZER" else review.adjacent(k, j)
        if not link:
            return None, "", "购买用途不符或缺少双方共同用途证据"
        return link, "仅比较" + link["use"] + "场景", ""
    if code == "WASHER":
        if any((word in a.form) != (word in b.form) for word in ("壁挂", "多筒或组合")):
            return None, "", "安装或分筒形态不同"
        if a.form.split("·")[0][:2] != b.form.split("·")[0][:2]:
            return None, "", "洗涤结构不同"
        if a.form != b.form and scale <= 1.45:
            return None, "只比较洗涤需求，烘干能力有差异或待核", ""
        if a.form == b.form and a.form == "滚筒洗烘" and scale <= 1.30:
            methods = {review.facets[x].get("P.drying_type") for x in (k, j)}
            if len(methods) > 1:
                return None, "烘干技术不同", ""
    if code == "REFRIGERATOR":
        if review.facets[k].get("P.refrigerator_type") != review.facets[j].get("P.refrigerator_type"):
            return None, "", "冰箱安装类别不符"
    if a.form != b.form:
        return None, "", "产品形态不同"
    if code == "FREEZER" and a.use == "酒柜" and scale <= 1.7 and scale > 1.30:
        return None, "同为酒柜，储酒容量有差异", ""
    if scale <= (1.20 if code == "TV" else 1.30):
        return None, ("屏幕尺寸不同，须核摆放空间" if code == "TV" and scale > 1.10 else ""), ""
    if code in ("WASHER", "RANGE_HOOD") and scale <= 1.55 and (joint or a.form == "双缸"):
        return None, "主规格差距较大，限同用途预算比较", ""
    return None, "", "主规格偏离"


def evaluate(review: Review, k: str, j: str, others: list[str], old: str):
    """One replacement against the two retained seats. Return a reproducible rejection reason."""
    a, b, prior = (review.products[s] for s in (k, j, old))
    if review.excluded(k, j):
        return None, "同款、品牌重合或双方均为我品"
    price, scale = ratio(a.price, b.price), ratio(a.scale, b.scale)
    previous = ratio(a.price, prior.price)
    if not price or not previous:
        return None, "无可比成交均价"
    if price >= previous:
        return None, "成交价没有更接近"
    if price >= 2:
        return None, "仍跨两倍"
    if not scale:
        return None, "主规格待核"
    joint = review.lead[k] & review.lead[j]
    link, note, reject = _fit(review, k, j, scale, joint)
    if reject:
        return None, reject
    peers = [review.products[s] for s in others]
    if any(b.brands & t.brands and b.model == t.model for t in peers):
        return None, "重复机型"
    if all(b.brands & t.brands for t in peers) and not all(prior.brands & t.brands for t in peers):
        return None, "三款集中于同一品牌"
    narrow = link and link["use"].endswith("窄位厨房换新")
    if link and not narrow and link["use"] != "商用冻储" and not any(t.use == a.use for t in peers):
        return None, "须保留原用途对手"
    if (review.code == "WASHER" and "洗烘" in a.form and a.form == prior.form
            and "洗烘" not in b.form and not any(t.form == a.form for t in peers)):
        return None, "须保留唯一同形态洗烘对手"
    if link and scale > 1.55 and not narrow:
        if price > 1.5:
            return None, "跨用途且主规格偏离，预算不够接近"
        if link["use"] in ("酒饮分储", "茶酒分储") and (ratio(a.scale, prior.scale) or 0) <= 1.30:
            return None, "不能拿跨用途远规格机型替掉相近主规格"
    if b.uncertain and not prior.uncertain and any(t != "缺画像节点" for t in b.uncertain):
        return None, "引入新的规格争议"
    x, y = (review.data["prices"].get(s, {}).get("cells", {}) for s in (k, j))
    weeks = len({t[0] for t in x.keys() & y.keys() if ratio(x[t], y[t]) <= 1.30})
    common = a.features & b.features
    if previous < 2:
        # A modest gap alone does not justify losing a specification or selling point.
        if note or weeks < 2 or price > 1.30 or previous - price < .15:
            return None, "未形成稳定的同档改善"
        if scale > (ratio(a.scale, prior.scale) or 1.30):
            return None, "主规格退化"
        for evidence in (review.lead, review.proof):
            if not review.lead[k] & evidence[old] <= evidence[j] | set().union(*(evidence[s] for s in others)):
                return None, "丢失前三共同购买理由"
        if not a.features & prior.features <= common | frozenset.union(*(a.features & t.features for t in peers)):
            return None, "丢失前三共同配置"
    elif (note and not (link or joint or common)) or (price > 1.9 and (link or previous - price < .15)):
        return None, "条件替代依据或预算改善不足"
    same_brand = sum(bool(t.brands & b.brands) for t in peers)
    cost = (log(price) + (.45 if review.code == "RANGE_HOOD" else 1.20) * log(scale)
            + .16 * bool(note) + .18 * bool(link) + .10 * same_brand - .04 * min(3, len(common))
            + .32 * bool(link and any(t.use != a.use for t in peers) and link["use"] != "商用冻储")
            - .06 * min(2, len(joint)) - .04 * min(2, weeks))
    return Option(j, price, scale, weeks, len(joint), link, note, cost), ""


def _revise(review, k, rows, candidates, protected):
    taken = {r["sku"] for r in rows}
    a = review.products[k]
    free = [i for i, row in enumerate(rows[:3])
            if row["selection"] == "补位" and row["sku"] != protected]
    changes = []

    def gap(i):
        return ratio(a.price, review.products[rows[i]["sku"]].price) or 0

    for i in sorted(free, key=lambda i: (-gap(i), -i)):
        previous = gap(i)
        if previous <= 1.30:
            continue
        old = rows[i]["sku"]
        other = [r["sku"] for n, r in enumerate(rows[:3]) if n != i]
        options = []
        for j in candidates - taken:
            option, _ = evaluate(review, k, j, other, old)
            if option:
                options.append(option)
        if not options:
            continue
        best = min(options, key=lambda x: (x.cost, x.sku))
        row = review.extra(k, best.sku, best.link)
        if best.caveat:
            row["limits"].append(best.caveat)
            row["review_status"] = "needs_review"
        rows[i] = dict(row, selection="补位", rank=i+1)
        taken.add(best.sku)
        changes.append(dict(old=old, new=best.sku, before=previous, after=best.price,
                            caveat=best.caveat, weeks=best.weeks, candidates=len(options)))
    if changes or any(gap(i) >= 2 for i in free):
        # Do not move a commercial ballot or a signed decision.
        def priority(i):
            b = review.products[rows[i]["sku"]]
            size = ratio(a.scale, b.scale)
            crossing = gap(i) >= 2
            # Keep a portable screen or wall-mounted appliance ahead of a different installation.
            installation = ("壁挂" in a.form) != ("壁挂" in b.form) or (
                review.code == "TV" and a.use != b.use)
            score = (gap(i) or 1) * (size or 1) ** .6 * (1.15 if rows[i].get("adjacent") else 1)
            return (installation, crossing, not gap(i), score)

        order = sorted(free, key=priority)
        items = [rows[i] for i in order]
        for i, r in zip(free, items):
            rows[i] = dict(r, rank=i+1)
            if gap(i) >= 2:
                rows[i]["limits"] = list(dict.fromkeys([*r["limits"], "跨价位参照，不能据此推定同预算竞争"]))
                rows[i]["review_status"] = "needs_review"
    return changes


def apply_budget(review: Review, board: dict, allowed: set[str], decisions: dict):
    """Recheck supplemental seats, retaining the full protected tracking graph and grant boundary."""
    main = board["main"]
    all_keys = set(main)
    logbook = {}
    inverse = {s: [] for s in main}
    for k, rows in sorted(main.items()):
        before = [r["sku"] for r in rows[:3]]
        protected = decisions.get(k, {}).get("peer")
        changes = _revise(review, k, rows, allowed if k in allowed else all_keys, protected)
        after = [r["sku"] for r in rows[:3]]
        if before != after:
            logbook[k] = dict(before=before, after=after, replacements=changes)
        for r in rows:
            inverse[r["sku"]].append(k)
    board["tracked_by"] = inverse
    return logbook
