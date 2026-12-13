"""New purchase contexts for uncovered subjects, using cited manufacturer slots only."""
from decimal import Decimal
import json
from pathlib import Path
import re

from tools.sku_competition.choices import Choice, _area, _quotes
from tools.sku_competition.matching import Product


def _signals(product, rules):
    return {name: [ref for ref, text in product.cited_slots.items() if re.search(pattern, text)]
            for name, pattern in rules.items()}


def _side(p, hits, common, omit_size):
    refs = list(dict.fromkeys(ref for need in common for ref in hits[need]))
    primary = p.positioning["evidence_id"]
    refs = [ref for ref in refs if ref != primary]
    extra = [k for k, text in p.cited_slots.items() if k != primary and
             (k.endswith((":3", ":2")) or ("商铺冷暖" in common and re.search("商铺|门店|建议适用面积", text)))]
    refs = list(dict.fromkeys(extra + refs[:6]))
    return dict(sku=p.sku, brand=p.row["品牌"], model=p.row["型号"], market=p.row["基础市场"],
                spec=p.row["原始规格"], size=None if omit_size else p.row.get("额定能力原值"),
                positioning=p.positioning, priorities=[
                    dict(evidence_id=ref, quote=p.cited_slots[ref], question="厂家原文", description="")
                    for ref in refs], tasks={})


def _model_area(product):
    """Disambiguate a family table only when the exact power class is stated in the model title."""
    if product.comparison_range:
        return product.comparison_range
    classes = re.findall(r"(?<![\d.至~–-])(\d+(?:\.\d+)?)\s*匹", product.positioning["title"])
    if len(classes) == 1:
        matched = {}
        for ref, text in product.cited_slots.items():
            for power, lo, hi in re.findall(
                    r"(?<![\d.])(\d+(?:\.\d+)?)匹机型建议适用面积\s*(\d+)\s*[-~～至–]\s*(\d+)\s*(?:㎡|m²|平方米|平米)", text):
                if power == classes[0] and 0 < int(lo) <= int(hi):
                    matched[int(lo), int(hi)] = ref
        if len(matched) == 1:
            (lo, hi), ref = next(iter(matched.items()))
            return lo, hi, ref
    return _area(product)


def _air(left, right, common):
    """One installation or a separately identified two-unit design, never add nominal capacity."""
    a, b = _model_area(left), _model_area(right)
    shops = all(any("商铺" in t or "门店" in t for t in p.cited_slots.values()) for p in (left, right))
    commercial = re.compile("商用|商铺|门店|办公室")
    if any(commercial.search(p.positioning["title"]) for p in (left, right)) and "商铺冷暖" not in common:
        return None
    if not a or not b:
        if (left.row["基础市场"] != right.row["基础市场"] or
                left.row["原始规格"].split(" · ")[0] != right.row["原始规格"].split(" · ")[0]):
            return None
        if any(commercial.search(p.positioning["title"]) for p in (left, right)):
            if not shops or left.row["原始规格"] != right.row["原始规格"]:
                return None
            return "商铺舒适方案", "双方均有商铺原文，仅比较商铺送风与舒适诉求，推荐面积待核，不得声称可覆盖同一面积或冷量等同"
        return "同形态舒适方案", "推荐面积待核，只比较具体舒适需求，负荷及适配待核，不能认定同等冷暖能力"
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    refs = f"依据 {a[2]} 和 {b[2]}"
    if lo <= hi:
        return "同空间选购方案", f"仅限推荐面积交集 {lo:g}–{hi:g} ㎡，制热和安装另核。{refs}"
    if "商铺冷暖" not in common or a[0] <= b[1]:
        return None
    # Screen a single existing shop with two equal service zones. This is NOT an engineering sizing rule.
    lo, hi = max(a[0] / 2, b[0]), min(a[1] / 2, b[1])
    if lo > hi or not shops:
        return None
    return ("商铺双机分区方案",
            f"同一商铺，单台本款建议 {a[0]:g}–{a[1]:g} ㎡，对手每台建议 {b[0]:g}–{b[1]:g} ㎡。"
            f"仅评估一台本款与两台同款对手分区送风，假定两个各 {lo:g}–{hi:g} ㎡的服务区。"
            "须有两个机位及足够供电，需核实实际负荷、气流、外机和安装费用。"
            "不能相加推定性能、面积或单机等效。"+refs)


def _venue(product):
    text = " ".join(v for k, v in product.cited_slots.items() if k.endswith((":1", ":2", ":3")))
    venues = set()
    if re.search("超市|便利店|商用|商超|商铺|商户|商家|家商|经营者|餐饮|商店", text):
        venues.add("商户")
    if re.search("家用|家庭|居家|客厅|家商|家居|卧室|母婴|小户型", text):
        venues.add("家庭")
    return venues


def _partitioned_laundry(product):
    """Require both multi-drum separation and drying; a slash in a model number proves neither."""
    text = " ".join(v for k, v in product.cited_slots.items() if k.endswith((":1", ":2")))
    return bool(re.search("多筒|双筒|三筒|四筒|分筒", text) and re.search("分区|分洗|专洗|独立清洗", text)
                and re.search("洗烘|烘干|双烘|即烘", text) and not re.search("另购|选配|不含|不支持|可搭配", text))


def _context(code, a, b, common):
    if code == "AC":
        return _air(a, b, common)
    if code == "TV":
        x, y = a.row["原始规格"], b.row["原始规格"]
        if not x.isdigit() or not y.isdigit() or min(int(x), int(y)) < .8 * max(int(x), int(y)):
            return None
        if x != y:
            return "相邻尺寸观影", "仅限同一空间可放下两款且接受屏幕大小变化，移动或固定安装为刚需时另核"
        return "同尺寸影音方案", "只比较明确共同用途，专有操作和画质特性不能推定相同"
    if code == "FREEZER":
        venues = _venue(a) & _venue(b)
        if not venues:
            return None
        limit = "仅限双方明示的" + "或".join(sorted(venues)) + "用途。"
        text = [" ".join(p.cited_slots.values()) for p in (a, b)]
        if "饮料冷藏" in common or "冷藏食品保鲜" in common:
            if not all(re.search("冷藏|冰吧|饮品保鲜|饮料保鲜", s) for s in text):
                return None
            return "冷藏用途方案", limit + "仅比较明确的冷藏用途，需核温区、摆放及取物方式，不能推定展示、藏酒或冷冻能力"
        if "低温冷冻囤货" not in common:
            return None
        return "冷冻储存方案", limit + "仅比较冷冻存货，要求陈列展示时另核，不把家用需求等同于商用"
    if code == "WASHER":
        if _partitioned_laundry(a) and _partitioned_laundry(b):
            return "分区洗烘方案", "仅核对明确的多筒分洗烘干需求，不推断套装构成、成交单元、容量、筒数等同或主机可换"
        compact = [bool(re.search("壁挂|迷你|mini|小型洗衣|内衣洗衣机", p.positioning["title"], re.I))
                   for p in (a, b)]
        if any(compact) and not all(compact):
            return None
        if all(compact):
            return "小件专洗方案", "仅限可选择安装方式的新购小件专洗，逐款核实安装条件，不得推定双方都能壁挂或嵌入"
    if a.row["基础市场"] != b.row["基础市场"]:
        return None
    return "共同任务方案", "只比较共同任务，安装和功能差异必须明确；有专属刚需则不适用"


def alternatives(code: str, anchor: Product, peers: list[Product], market, cuts, prices, refs, disputed) -> list[Choice]:
    """Only retrieve from the checked external-brand partition. No edge is admitted at retrieval."""
    rules = json.loads(Path(__file__).with_suffix(".json").read_bytes()).get(code, {})
    if not rules or not anchor.positioning:
        return []
    left = _signals(anchor, rules)
    ranked = []
    for peer in peers:
        if not peer.positioning or peer.sku == anchor.sku or peer.row["品牌"] == anchor.row["品牌"]:
            continue
        kit = bool(anchor.declared_set and peer.declared_set)
        divided = code == "WASHER" and _partitioned_laundry(anchor) and _partitioned_laundry(peer)
        if not (kit or divided) and any(p.offer_conflicts or p.declared_set for p in (anchor, peer)):
            continue
        right = _signals(peer, rules)
        shared = [k for k in rules if left[k] and right[k]]
        if not shared:
            continue
        context = _context(code, anchor, peer, shared)
        if not context:
            continue
        route, note = context
        limits = [note]
        masked = anchor.sku in disputed or peer.sku in disputed
        quotes = {} if kit or divided else _quotes(anchor, peer, prices, refs, market, cuts)
        if divided:
            limits.append("仅限实际具有大小件独立分洗需求、两种安装方案均可接受时")
        elif kit:
            route = "洗烘套装方案"
            limits.append("仅限两套洗护方案，不比较整套报价、容量或主机")
        elif masked:
            route = "容量待核的用途比较"
            limits.append("屏蔽争议量值，不判断容量、分档或机位等同")
        if route == "商铺双机分区方案":
            if quotes:
                limits.extend(f"{ch}本款单台{q['anchor']}元，对手单台{q['peer']}元，"
                              f"两台硬件估算{2 * Decimal(q['peer']):.2f}元，非整套报价。"
                              + " / ".join(q["sources"]) for ch, q in quotes.items())
            quotes = {}
            limits.append("双机总预算和安装费用待核，不判断同预算")
        elif not quotes and not (kit or divided):
            limits.append("缺成对价格，仅比较用途")
        elif quotes and not any(q["in_budget"] for q in quotes.values()):
            limits.append("仅限接受价差且有明确收益或节省理由")
        edge = Choice(anchor=_side(anchor, left, shared, bool(kit or divided or masked)),
                      peer=_side(peer, right, shared, bool(kit or divided or masked)),
                      prices=quotes, needs=shared, shared_tasks=[], route=route, limits=limits)
        ratio = max((min(Decimal(q["anchor"]), Decimal(q["peer"])) / max(Decimal(q["anchor"]), Decimal(q["peer"]))
                     for q in quotes.values()), default=0)
        score = (anchor.row["原始规格"] != peer.row["原始规格"], -len(shared),
                 not any(q["in_budget"] for q in quotes.values()), -ratio, peer.sku)
        ranked.append((score, edge))
    return [edge for _, edge in sorted(ranked, key=lambda entry: entry[0])]
