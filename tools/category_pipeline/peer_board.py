"""Published product board. Keep commercial ballots and candidate evidence immutable."""
import re
from typing import TypedDict

from intake import require
from peer_countercheck import countercheck
from peer_substitutes import Product, rank_products, _distance
from peer_tracking import _proofs
from peer_use import buying_use
from run import fingerprint


FOCUS = {
    "TV": "miniled oled",
    "WASHER": "drying drying_type",
    "REFRIGERATOR": "ice_maker door_diverse",
    "RANGE_HOOD": "product_style wind_section",
    "FREEZER": "refrigeration_method",
    "ELECTRIC_WATER_HEATER": "heating_method control_mode",
    "AC": "temperature fresh_ac",
}
COMMON = {
    "AC": "is_frequency energy_level_merge self_cleaning fresh_ac ai_wifi",
    "FREEZER": "refrigeration_method energy_level temperature_control compressor if_glass",
    "TV": "wlnew miniled oled screen_refresh_rate back_light_type smart_system",
    "WASHER": "is_frequency drying_type energy_level motortype smart",
    "REFRIGERATOR": "refrigeration is_frequency energy_level tem_control door_diverse",
    "RANGE_HOOD": "panel_material max_pressure noise wifi",
    "ELECTRIC_WATER_HEATER": "energy_level heating_method",
}
ADJACENT = {
    "FREEZER": {"酒饮分储": "储酒|红酒|酒品|酒架|酒饮|酒水|茶酒|酒类|窖藏", "商用冻储": "商用|门店|商超|店铺|经营|便利店"},
    "TV": {"小屏投屏": "投屏|同屏|镜像", "小屏护眼": "护眼|低蓝光|无频闪|不闪屏"},
}


class Inputs(TypedDict):
    graph: dict
    purposes: dict
    markets: dict
    scope: dict
    attributes: dict
    passages: dict
    prices: dict
    capacity: str


def valid(value):
    return str(value or "").strip() not in {"", "0", "0.0", "-", "--", "未知", "其他", "暂无", "NULL", "N/A", "未定义"}


def ratio(a, b):
    return round(max(a, b) / min(a, b), 6) if a and b else None


def product(data, sku):
    from tools.metric_graph.sources import _key
    code = data["graph"]["scope"]["category_code"]
    node = data["graph"]["nodes"].get(sku, {})
    dim = data["attributes"][sku]
    attrs = {**dim, **{key[2:]: v["raw"] for key, v in node.get("parameters", {}).items()}}
    brand = node.get("brand") or dim["brand_name"]
    model = node.get("model") or dim["model_name"]
    brands = frozenset(_key(b) for b in (brand, dim["brand_name"], dim.get("sub_brand_name")) if valid(b))
    scale = data["markets"]["members"].get(sku, {}).get("capacity") or float(dim[data["capacity"]] or 0) or None
    price = float(node.get("price") or 0) or None
    text = data["passages"].get(sku, {})
    intro = " ".join(t for k, t in text.items() if k.split(".")[0] in ("E1", "E2"))
    fit = buying_use(code, attrs, scale, intro, model)
    features = frozenset(k + "=" + str(attrs[k]) for k in COMMON[code].split() if valid(attrs.get(k)))
    if not node:
        price = data["prices"].get(sku, {}).get("mean")
    return Product(sku, code, brands, _key(model), data["scope"][sku]["own"], fit.use, fit.form,
                   scale, price, features, ("graph/" if node else "dim/") + sku,
                   fit.flags if node else ("缺画像节点",))


class Review:
    def __init__(self, data):
        self.data = data
        self.graph = data["graph"]
        self.code = self.graph["scope"]["category_code"]
        self.nodes = self.graph["nodes"]
        self.policy = self.graph["tracking"]["policy"]
        self.products = {k: product(data, k) for k in sorted(data["scope"])}
        self.focus = {"P." + key for key in FOCUS[self.code].split()}
        self.proof, self.lead, self.facets, self.fields = {}, {}, {}, {}
        for k in self.products:
            node = self.nodes.get(k, {})
            doc = data["purposes"]["products"].get(k, {"links": {}})
            self.proof[k] = set(_proofs(doc)) if node else set()
            self.lead[k] = set(node.get("lead", {}))
            self.facets[k] = {f: row["raw"] for f, row in node.get("parameters", {}).items()
                              if row.get("evidence_id") and valid(row.get("raw"))}
            self.fields[k] = self.focus | {i["field"] for link in doc["links"].values()
                                           if link["level"] == "lead" for i in link.get("config_sources", [])}
        self.values = {}
        self.edges = {k: {r["sku"]: r for r in rows} for k, rows in self.graph["peers"].items()}

    def excluded(self, k, j):
        a, b = self.products[k], self.products[j]
        return k == j or bool(a.brands & b.brands) or (a.own and b.own)

    def compare(self, k, j):
        if (k, j) in self.values:
            return self.values[k, j]
        a, b = self.products[k], self.products[j]
        form = self.policy["form"]
        left, right = self.facets[k], self.facets[j]
        different = {f for f in left.keys() & right.keys() if left[f] != right[f]}
        forms = {form} & different
        if a.use != b.use:
            forms.add("用途")
        if (self.code in {"WASHER", "TV", "REFRIGERATOR", "FREEZER", "AC"} and a.form and b.form
                and a.form != b.form and not any(x in a.form + b.form for x in ("未知", "待核"))):
            forms.add("形态")
        fields = self.fields[k] | {q for q, v in self.nodes.get(k, {}).get("conditions", {}).items() if v}
        weeks = self.data["prices"]
        x, y = (weeks.get(t, {}).get("cells", {}) for t in (k, j))
        near = sorted({w[0] for w in x.keys() & y.keys() if ratio(x[w], y[w]) <= 1 + self.policy["price_gap"]})
        result = (self.lead[k] & self.lead[j], self.lead[k] & self.proof[j], forms,
                  different & fields, ratio(a.price, b.price), ratio(a.scale, b.scale), near)
        self.values[k, j] = result
        return result

    def improves(self, k, old, new, margin):
        aj, ac, af, ad, ap, az, aw = self.compare(k, old)
        bj, bc, bf, bd, bp, bz, bw = self.compare(k, new)
        if not bj or not (aj <= bj and ac <= bc and bf <= af and bd <= ad):
            return []
        if (bf or not (ap and bp and az and bz) or bp > min(ap, 1 + self.policy["price_gap"])
                or bz > min(az, 1 + self.policy["scale_gap"]) or len(bw) < max(2, len(aw))):
            return []
        b = self.products[new]
        if b.uncertain or any(x in b.form for x in ("待核", "未知")):
            return []
        fields = set(self.nodes[k]["conditions"]) | self.fields[k] | {self.policy["form"]}
        x, y, z = (self.facets[t] for t in (k, old, new))
        for q in fields & x.keys() & y.keys():
            if (x[q] == y[q] or q in af | ad) and x[q] != z.get(q):
                return []
        reasons = []
        if bj - aj:
            reasons.append("共同主打增加")
        if af - bf:
            reasons.append("产品形态")
        if any(x[q] not in ("无", "否", "不支持") for q in ad - bd):
            reasons.append("关键配置")
        if ap > 1 + self.policy["price_gap"] and len(aw) < 2:
            reasons.append("近价不足")
        if (ap - bp >= margin and len(bw) > len(aw)) or (az - bz >= margin and bp < ap):
            reasons.append("规格或预算")
        return reasons

    def assess(self, k, rows, screen, margin):
        top = [row["sku"] for row in rows[:3]]
        flags, order, choices = set(), [], []
        if screen.get("gaps"):
            flags.add("配置整榜")
        if not top or k not in self.nodes:
            return top, [], sorted(flags)
        n = self.nodes
        first = top[0]
        covered = set().union(*(self.lead[k] & self.lead[t] for t in top))
        positions = {r["sku"]: r for r in rows}
        possible = []
        for j in sorted(self.edges[k].keys() - set(top)):
            edge = self.edges[k][j]
            if self.excluded(k, j) or edge["unknown"] or edge["priority"] == "review":
                continue
            if not self.lead[k] & self.lead[j]:
                continue
            joint, _, form, _, price, size, weeks = self.compare(k, j)
            if (not form and price and price <= 1 + self.policy["price_gap"] and len(weeks) >= 2
                    and size and size <= 1 + self.policy["scale_gap"]):
                possible.append(j)
                if joint - covered:
                    flags.add("核心利益")
        count = 0
        for i, old in enumerate(top):
            _, _, form, _, price, _, weeks = self.compare(k, old)
            if form:
                flags.add("产品形态")
            if price and price > 1 + self.policy["price_gap"] and len(weeks) < 2:
                flags.add("价格档次")
            if i and old in n and first in n and not self.excluded(k, old):
                why = self.improves(k, first, old, margin)
                if why:
                    flags.add("第一名")
                    a, b = positions[first], positions[old]
                    roles = a["roles"]
                    if not (("volume" in roles and n[old]["units"] < n[first]["units"])
                            or ("persistence" in roles and b["hits"] < a["hits"])):
                        order.append((old, why))
            if old not in n:
                continue
            alternatives = []
            for j in possible:
                if n[j]["brand"] != n[old]["brand"] and any(n.get(t, {}).get("brand") == n[j]["brand"] for t in top):
                    continue
                why = self.improves(k, old, j, margin)
                if why:
                    flags.add("更优落选")
                    if set(positions[old]["roles"]) in ({"purpose"}, {"fit"}):
                        alternatives.append((old, j, why))
            if alternatives:
                count += 1
                if len(alternatives) == 1:
                    choices.extend(alternatives)
        if screen.get("review_status") == "candidate":
            old, j = next((x, y) for x, y in zip(top, screen["proposed"]) if x != y)
            why = self.improves(k, old, j, margin)
            if why and not self.excluded(k, j):
                choices = [(old, j, ["配置整榜", *why])]
        if len(choices) == 1 and (count == 1 or "配置整榜" in choices[0][2]):
            old, j, why = choices[0]
            top[top.index(old)] = j
            return top, why, sorted(flags)
        if len(order) == 1:
            j, why = order[0]
            top.remove(j)
            return [j, *top], ["第一名", *why], sorted(flags)
        return top, [], sorted(flags)

    def screen(self, main):
        """Use the independent configuration check where each product has comparable evidence."""
        raw, edges = {}, {}
        for k in self.nodes:
            raw[k] = [r for r in main.get(k, []) if r["sku"] in self.nodes]
            extras = [dict(sku=r["sku"], close_weeks=r["close"], priority="review", unknown=True)
                      for r in raw[k][:3] if r["sku"] not in self.edges[k]]
            edges[k] = [*self.graph["peers"][k], *extras]
        view = dict(self.graph, tracking=dict(self.graph["tracking"], main=raw), peers=edges)
        return countercheck(view, self.data["markets"], self.focus)["results"]

    def audit(self, main):
        screen = self.screen(main)
        results = {}
        for k in self.products:
            rows = main.get(k, [])
            trial = [self.assess(k, rows, screen.get(k, {}), t) for t in (.05, .10, .15)]
            proposed, reasons, flags = trial[1]
            top = [row["sku"] for row in rows[:3]]
            results[k] = dict(before=top, proposed=proposed, stable=all(x[0] == proposed for x in trial),
                              reasons=reasons, flags=flags, variants=[x[0] for x in trial])
        return results

    def adjacent(self, k, j):
        a, b = self.products[k], self.products[j]
        size = ratio(a.scale, b.scale)
        if not size:
            return None
        names = []
        if self.code == "FREEZER":
            if {a.use, b.use} == {"酒柜", "冰吧"} and size <= 1.55:
                names = ["酒饮分储"]
            if {a.use, b.use} == {"商用冷冻柜", "家用卧式冷冻"} and size <= 1.4:
                names = ["商用冻储"]
        if (self.code == "TV" and a.use == "小尺寸移动屏" and b.use == "小屏电视"
                and max(a.scale, b.scale) <= 40 and size <= 1.30):
            names = ["小屏投屏", "小屏护眼"]
        for name in names:
            pattern = ADJACENT[self.code][name]
            refs = [next((r for r, t in self.data["passages"].get(s, {}).items()
                          if re.search(pattern, t)), None) for s in (k, j)]
            if all(refs):
                return dict(use=name, refs=refs)

    def extra(self, k, j, link):
        a, b = self.products[k], self.products[j]
        joint, covered, forms, diff, price, scale, near = self.compare(k, j)
        other = self.proof[k] & self.lead[j] - joint
        unknown = self.fields[k] - (self.facets[k].keys() & self.facets[j].keys())
        risks = list(dict.fromkeys(a.uncertain + b.uncertain))
        if not price:
            risks.append("成交价待核")
        elif price >= 2:
            risks.append("价差达到两倍")
        if not scale or scale > 1.3:
            risks.append("规格待核" if not scale else "规格相差超过三成")
        if forms:
            risks.append("形态或用途有差异")
        if link:
            risks.append("相邻用途")
        return dict(sku=j, joint=sorted(joint), covered=sorted(covered - joint), other=sorted(other),
                    backup=sorted((self.proof[k] & self.proof[j]) - covered - other),
                    same=not forms, changes=sorted(diff), unknown=sorted(unknown), close=near,
                    current=bool(near), persistent=False, roles={}, hits=0, price_ratio=price,
                    scale_ratio=scale, shared=sorted(a.features & b.features), limits=risks,
                    use=link["use"] if link else a.use, adjacent=link, evidence=[a.evidence, b.evidence],
                    review_status="needs_review" if risks else "evidence_checked")

    def publish(self, allowed):
        """Apply only unambiguous changes once against the commercial ballot, never against prior patches."""
        raw = self.graph["tracking"]["main"]
        checks = self.audit(raw)
        need = {k for k in self.products if len(raw.get(k, [])) < 3}
        require(self.nodes.keys() <= allowed <= self.products.keys(), "品类名单与授权不一致")
        picks = rank_products([self.products[k] for k in sorted(allowed)], need & allowed)
        picks.update(rank_products(list(self.products.values()), need - allowed))
        main = {}
        inverse = {k: [] for k in self.products}
        for k, case in checks.items():
            top = case["proposed"] if case["stable"] else case["before"]
            original = {r["sku"]: r for r in raw.get(k, [])}
            order = list(top)
            links = {}
            for p in picks.get(k, []):
                if len(order) < 3 and p.sku not in order:
                    order.append(p.sku)
            if len(order) < 3:
                options = []
                for j in sorted(allowed if k in allowed else self.products):
                    if j in order or self.excluded(k, j):
                        continue
                    link = self.adjacent(k, j)
                    if link:
                        score = _distance(self.products[k], self.products[j], .72)
                        score -= .04 * len(self.lead[k] & self.proof[k] & self.proof[j])
                        options.append((score, j, link))
                for _, j, link in sorted(options)[:3-len(order)]:
                    order.append(j)
                    links[j] = link
            require(len(set(order)) == len(order) == 3, f"缺少有用途证据的竞品 {k}")
            order.extend(j for j in original if j not in order)
            main[k] = []
            for pos, j in enumerate(order, 1):
                row = original.get(j)
                if row is None:
                    require(not self.excluded(k, j), "新增竞品身份冲突")
                    row = self.extra(k, j, links.get(j))
                reason = "补位" if j not in top and j not in original else (
                    "反向验证" if pos <= 3 and top != case["before"] else "原榜")
                main[k].append(dict(row, rank=pos, selection=reason))
                inverse[j].append(k)
        return dict(main=main, tracked_by=inverse, weeks=self.graph["tracking"]["weeks"]), checks


def verify(board, graph, allowed):
    main = board["main"]
    source = graph["tracking"]
    require(board["weeks"] == source["weeks"] and source["main"].keys() <= main.keys(), "主榜来源或周次错误")
    inverse = {k: [] for k in main}
    for k, rows in sorted(main.items()):
        peers = [r["sku"] for r in rows]
        require(3 <= len(set(peers)) == len(rows) and k not in peers and set(peers) <= main.keys()
                and (k not in allowed or set(peers) <= allowed)
                and all(r["rank"] == i for i, r in enumerate(rows, 1)), "身份、数量、顺位或授权错误")
        require({r["sku"] for r in source["main"].get(k, [])} <= set(peers), "原始经营对手丢失")
        for j in peers:
            inverse[j].append(k)
    require(board["tracked_by"] == inverse, "正反向名单不一致")
    return fingerprint(board)
