"""Apply reviewed channel, space and purchasing-position rules independently per market."""

from collections import defaultdict
from dataclasses import dataclass, replace
import re

from . import focused, positioning as model
from .fit import GraphFacts, assess, graph_candidates
from .purchases import reasons_for


@dataclass(frozen=True)
class Membership:
    basis: str
    ref: str
    reason: str
    context: str = ""
    context_sources: tuple[str, ...] = ()


PROMOTION = {"卧室长期节能": "S05", "卧室低噪定位": "S07", "室外新风定位": "S16", "室内净化定位": "S17"}
SPACE = ("S02", "S03", "S04", "S05", "S09", "S10", "S11", "S12", "S13", "S14")
HOUSE = r"家庭|家居|住宅|居住|家用|住户|租房|自住|卧室|客厅|房主|小户型|大户型"
AREA_GUIDE = "https://scjgj.sh.gov.cn/923/20240822/2c984a7291661a0301917940df9d7663.html"
AREA_RANGE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-|—|–|~|～|至|到)\s*(\d+(?:\.\d+)?)\s*(?:平方米|平米|㎡|m[²2]|平(?=大|空|房|卧|客|$))",
    re.I,
)


def room_area(sku, note):
    """优先读取可对应本机的制冷适用面积；缺失时采用制冷量参考推算。"""
    stated = {}
    if not sku.mixed_claims:
        for slot in sku.slots:
            if slot.n == 3:
                continue
            for sentence in model.excerpts(slot.body):
                # 先切分系列规格，再比对匹数/冷量；跳过未标明目标规格的多选项行。
                matches = list(AREA_RANGE.finditer(sentence))
                if len(matches) != 1 or not re.search(r"适用|适配|覆盖|推荐|适合|建议|制冷面积", sentence):
                    continue
                if re.search(r"制热面积|供暖面积", sentence):
                    continue
                sizes = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*匹", sentence)
                watts = re.findall(r"制冷量\s*(\d+)\s*[W瓦]", sentence, re.I)
                if (sizes and set(sizes) != {sku.hp}) or (watts and set(map(int, watts)) != {sku.watts}):
                    continue
                a, b = map(float, matches[0].groups())
                if 0 < a <= b:
                    stated.setdefault((a, b), slot.eid)
    if len(stated) == 1:
        (a, b), eid = next(iter(stated.items()))
        return f"{a:g}–{b:g}㎡", "本款明示", eid
    if len(note.get("size_options", [])) > 1:
        return "小房间，1–1.5匹范围内；具体㎡待核", "规格冲突", " / ".join(note["sources"])
    if sku.watts > 0:
        area = f"约{round(sku.watts / 220)}–{round(sku.watts / 150)}㎡"
        return (
            area,
            "按冷量估算" + ("（资料存在多个范围）" if stated else ""),
            f"参数表:{sku.key}，{sku.watts}W；{AREA_GUIDE}",
        )
    return (
        f"{note.get('retail_size', sku.hp)}匹档；具体㎡待核",
        "缺本款额定冷量",
        " / ".join(note.get("sources", [])),
    )


def supply_fit(sku, code):
    """只在规格和预算通过后识别住宅购买者。判断空间大小不依赖卖点文案。"""
    customer = sku.slots[2]
    if not re.search(HOUSE, customer.title + customer.body):
        return None
    reason = f"{customer.title}。按本款机型、冷量和渠道预算归入对应住宅配机市场。"
    refs = f"{customer.eid} / 参数表:{sku.key}"
    if code in ("S05", "S13", "S14"):
        # 改善/升级涉及选择理由，仍要有本款宣传支撑，但面积判断独立于该宣传。
        topics = {
            "electricity",
            "temperature",
            "wind-feel",
            "distribution",
            "cleaning",
            "ambient-range",
            "defrost",
            "durability",
            "warranty",
            "styling",
            "purification",
            "components",
        }
        upgrade = next(
            (
                s
                for s in sku.slots
                if s.n in (1, 2, 4, 5, 6)
                and s.topics & topics
                and re.search(
                    r"省电|节能|精控|控温|控风|送风|风感|避让|防直吹|温域|高温|低温|恒暖|能效|除菌|耐用|铜|清洁|包修|质保|设计",
                    s.title,
                )
            ),
            None,
        )
        if not upgrade:
            return None
        refs += " / " + upgrade.eid
        reason += " 本款改善卖点：" + upgrade.title
    return Membership("住宅空间适配推定", refs, reason)


def quartiles(skus):
    values = defaultdict(list)
    for sku in skus:
        if sku.form == "挂式" and sku.hp in ("1", "1.5"):
            for channel, price in sku.offers.items():
                values[channel, sku.hp].append(price)
    return {k: sorted(v)[(len(v) - 1) // 4] for k, v in values.items()}


def budget_fit(sku, channel, price, parameters, note, cuts):
    sizes = set(note.get("size_options", [sku.hp]))
    if sku.form != "挂式" or not sizes or not sizes <= {"1", "1.5"} or price > 2200:
        return None
    if parameters["temperature"] != "单冷" and parameters["is_frequency"] != "定频":
        return None
    if any((channel, hp) not in cuts or price > cuts[channel, hp] for hp in sizes):
        return None
    return Membership(
        "入门配机适配推定",
        f"参数表:{sku.key} / 十月量价:{sku.key}:{channel}",
        "小房间壁挂机，登记为单冷或定频，各可能匹数下都处在同渠道低价四分位。出租、首装及冷暖动机未证实。",
    )


def match_offer(sku, price, channel, profile, focused_result, conf, params, note, cuts, content=None):
    code = profile.code
    fallback = budget_fit(sku, channel, price, params, note, cuts) if code == "S01" else None
    status, reason = model.physical(sku, profile, price)
    if status:
        return fallback, status, reason
    for claim, explanation in note.get("claims", {}).items():
        if PROMOTION[claim] == code:
            return Membership("同型号官方定位补证", " / ".join(note["sources"]), explanation), "", ""
    if code in focused.CODES:
        finding = focused_result[code]
        if finding.level == focused.POSITION:
            return Membership("宣传定位证据", finding.evidence, finding.reason + "；" + finding.quote), "", ""
        return None, finding.level, finding.reason
    result = content if content is not None else model.match_content(sku, profile, conf)
    if result["status"] == "入围":
        ref = result["evidence_id"]
        if note.get("retail_size"):
            ref += " / " + " / ".join(note["sources"])
        return (
            Membership("原图谱及宣传", ref, result["quote"], result["context"], result["context_sources"]),
            "",
            "",
        )
    if code in SPACE and not sku.mixed_claims:
        fallback = supply_fit(sku, code)
    return fallback, result["status"], result["reason"]


def match_batch(snapshot, conf, sku_code=None, *, purchase_evidence=True, catalog=None):
    profiles = [model.Profile(**p) for p in conf["profiles"]]
    if catalog:
        profiles = [replace(p, **{k: catalog[p.code][k] for k in ("tasks", "audience", "scenes", "concerns")})
                    for p in profiles]
    model.validate_config(conf, profiles, snapshot.labels)
    if sku_code and not any(s.key == sku_code for s in snapshot.products):
        raise ValueError(f"没有这个 SKU: {sku_code}")
    cuts = quartiles(snapshot.products)
    skus = {}
    evidence = []
    for original in snapshot.products:
        if sku_code and original.key != sku_code:
            continue
        key = original.key
        note = snapshot.supplements.get(key, {})
        effective = replace(original, hp=note.get("retail_size", original.hp))
        facts = GraphFacts.from_sku(effective) if catalog else None
        focused_result = {
            p.code: focused.inspect_sku(original, p, conf) for p in profiles if p.code in focused.CODES
        }
        content = {
            p.code: model.match_content(effective, p, conf, purchase_evidence=purchase_evidence)
            for p in profiles
        }
        if catalog:
            for p in profiles:
                match = content[p.code]
                extra = graph_candidates(effective, p, conf, match)
                if extra:
                    match.setdefault("candidates", []).extend(extra)
                    if match["status"] != "入围":
                        match.update(status="入围", evidence_id=extra[0][5].eid, quote=extra[0][6])
        markets = set()
        decisions = {}
        for channel, price in sorted(original.offers.items()):
            decisions[channel] = {}
            for p in profiles:
                edge, status, reason = match_offer(
                    effective,
                    price,
                    channel,
                    p,
                    focused_result,
                    conf,
                    snapshot.parameters[key],
                    note,
                    cuts,
                    content[p.code],
                )
                # Direct outcome evidence can establish a new membership when
                # the old topic catalogue missed its slot. Keep physical and
                # model provenance checks identical to all other entry paths.
                direct = (
                    purchase_evidence
                    and edge is None
                    and p.code in {"S15", "S16"}
                    and not effective.mixed_claims
                    and content[p.code].get("context")
                    and not model.physical(effective, p, price)[0]
                )
                if direct:
                    ctx = content[p.code]
                    edge = Membership("本款原文及场景", "", "", ctx["context"], ctx["context_sources"])
                if edge is None:
                    decisions[channel][p.code] = {"status": status, "reason": reason}
                    if catalog and not model.physical(effective, p, price)[0] and not effective.mixed_claims:
                        decisions[channel][p.code]["fit"] = assess(facts, catalog[p.code], [])[0]
                    continue
                purchases = []
                if purchase_evidence:
                    matches = content[p.code]
                    if not matches.get("candidates") and edge.basis == "住宅空间适配推定":
                        matches = model.match_content(
                            effective,
                            p,
                            conf,
                            purchase_evidence=True,
                            entry_context=(effective.slots[2].title, [3]),
                        )
                    purchases = reasons_for(effective, p, conf, edge, matches.get("candidates", []))
                    if catalog:
                        fit, purchases = assess(facts, catalog[p.code], purchases)
                        if not purchases:
                            num, den = catalog[p.code]["fit_policy"]["minimum_fraction"]
                            uncertain = not fit["core"] or any(
                                (fit["scores"][c][0] + fit["scores"][c][2]) * den >= fit["scores"][c][1] * num
                                for c in fit["evidenced"]
                            )
                            decisions[channel][p.code] = {
                                "status": "待核" if uncertain else "未匹配",
                                "reason": "缺少有图谱支持的核心方向" if not fit["core"] else "方向画像证据未达门槛",
                                "fit": fit,
                            }
                            if catalog[p.code]["fit_policy"]["required_any"] and not fit["anchors"]:
                                decisions[channel][p.code].update(status="待核", reason="缺少本场必要情境的图谱证据")
                            elif fit["graph_review"]:
                                decisions[channel][p.code].update(status="待核", reason="客群原文与已关联需求节点需复核")
                            continue
                    if not purchases:
                        decisions[channel][p.code] = (
                            {"status": status, "reason": reason}
                            if direct
                            else {
                                "status": "待核",
                                "reason": "缺少本场具体购买理由",
                                "source": edge.ref,
                                "quote": edge.reason,
                            }
                        )
                        continue
                markets.add(p.code)
                decisions[channel][p.code] = {"status": "入围", "basis": edge.basis}
                if catalog:
                    decisions[channel][p.code]["fit"] = fit
                if edge.context:
                    decisions[channel][p.code].update(
                        context=edge.context, context_sources=edge.context_sources
                    )
                evidence.append(
                    dict(
                        sku=key,
                        model=original.model,
                        market=p.code,
                        **({"fit": fit} if catalog else {}),
                        channel=channel,
                        price=f"{price:.2f}",
                        basis=edge.basis,
                        source=purchases[0]["source"] if purchase_evidence else edge.ref,
                        reason=purchases[0]["quote"] if purchase_evidence else edge.reason,
                        **(
                            {"purchases": purchases, "basis_source": edge.ref, "basis_quote": edge.reason}
                            if purchase_evidence
                            else {}
                        ),
                    )
                )
        area, area_basis, area_source = room_area(original, note)
        needs_review = not decisions or any(
            d["status"] == "待核" for channel in decisions.values() for d in channel.values()
        )
        skus[key] = dict(
            model=original.model,
            raw_row_id=original.row,
            markets=sorted(markets),
            channel_decisions=decisions,
            area=area,
            area_basis=area_basis,
            area_source=area_source,
            status="入围" if markets else "待核" if needs_review else "无已确认归属",
        )
    return skus, evidence
