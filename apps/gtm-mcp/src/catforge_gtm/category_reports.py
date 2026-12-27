"""Shared explanations for public 1.3 and the signed OpenClaw study, from the same edition."""
import re

from pydantic import JsonValue

from .catalog import ProductScope, Record, Text, canonical_hash, require
from .categories import RoutingError
from .category_grounding import focus_pair, topic_gaps
from .manager_brief import name
from .public_contract import Scope
from .public_report import Document, subject
from .purchase_outcomes import contrasts, difference_rows, requested, shared_material
from .research import Draft, follow, part, present

LIMITS = {
    "unresolved": "部分证据归属仍待核", "withheld": "部分产品主张暂缓使用",
    "unpaired": "部分主张缺少成对依据", "held": "部分关联保留待核", "pending": "部分关系待核",
    "unaccounted": "部分资料尚未归入价值主题", "removed_support": "部分支撑已撤下",
    "withheld_fields": "部分主题暂缓判断", "core_without_standard": "部分核心主张缺少选择标准",
    "unranked": "部分主推卖点尚未纳入整机购买理由", "source_conflicts": "厂家资料存在冲突", "disagreement": "部分依据不一致",
}
KINDS = {"price": "价格接近", "functional": "功能相关", "direct": "直接关联", "internal": "同门"}
DECISION = {"common": "双方均有依据", "partial": "部分重合", "shared_standard": "可对照同一选择标准",
            "route_candidate": "可能存在替代方案，待核", "reported_rate": "厂家标称值可供核对",
            "unknown": "对方依据不足"}


def _limits(card):
    if not card:
        return "仅有市场资料，缺少产品画像，不能据此排除竞争。"
    notes = list(dict.fromkeys(LIMITS.get(k, "部分材料适用范围待核") for k in card["limits"]))
    return "，".join(notes) + "。" if notes else ""


def _topics(pack, card, level):
    return [pack.topics[key] for key, item in card["fields"].items() if item["level"] == level]


def _position(pack, card):
    if not card:
        return _limits(card)
    main = _topics(pack, card, "lead")
    options = _topics(pack, card, "option")
    message = "所在市场为" + (card["market"] or "待核") + "。"
    message += "主打" + "、".join(main) + "。" if main else "目前未确认主打主题。"
    if options:
        message += "可选关注点包括" + "、".join(options[:4]) + "。"
    if card.get("role_summary"):
        message += card["role_summary"]
    return message


def _tracking(pack, row):
    joint = [pack.topics[k] for k in row["joint"]]
    reason = "共同主打" + "、".join(joint) if joint else "尚无共同主打主题"
    if not joint:
        for field, label in (("covered", "本款主打、对方也有依据"), ("other", "对方主打、本款也有依据")):
            if row[field]:
                reason += "。" + label + "的有" + "、".join(pack.topics[k] for k in row[field])
    window = "近四周" if row["current"] else "历史窗口"
    if row["close"]:
        reason += f"。{window}有{len(row['close'])}周在同渠道成交价接近"
    if row.get("selection") == "补位":
        reason += "。按" + row["use"] + "选入产品对标，不代表成交压力"
    if row.get("limits"):
        reason += "。" + "、".join(row["limits"])
    if row.get("comparison_note"):
        reason += "。" + row["comparison_note"]
    if row["same_segment"] is None:
        return reason + "。"
    return ("同一细分市场" if row["same_segment"] else "跨细分市场") + "，" + reason + "。"


def _basis(pack, a, b):
    kinds = (*pack.broad.get((a, b), ()), *pack.broad.get((b, a), ()))
    return "、".join(dict.fromkeys(KINDS[k] for k in kinds))


def _rank(pack, a, b):
    return pack.cards.get(a, {}).get("tracking", getattr(pack, "market_tracking", {}).get(a, {})).get(b)


def _published_order(pack, grant, q, key, primary):
    """Keep own-brand impact separate from a competitor's full, authorised product board."""
    if q.own or q.own_skus or q.view == "choices" or not getattr(pack, "board_digest", None):
        return primary
    rows = pack.cards.get(key, {}).get("tracking", pack.market_tracking.get(key, {}))
    granted = grant.own | grant.competitors
    return [sku for sku in sorted(rows, key=lambda k: rows[k]["rank"])
            if sku in granted and rows[sku]["rank"] <= q.top_n]


def _directions(pack, a, b):
    out, back = _rank(pack, a, b), _rank(pack, b, a)
    lines = []
    if out:
        lines.append(f"我品将对方列为主要跟踪第{out['rank']}位。")
    if back:
        lines.append(f"对方将我品列为主要跟踪第{back['rank']}位。")
    if lines:
        context = "以我品为参照，" if out else "以对方为参照，"
        return "".join(lines) + context + _tracking(pack, out or back)
    basis = _basis(pack, a, b)
    if basis:
        return f"两款存在广义关联（{basis}），未进入彼此主要跟踪名单。"
    return "本次为指定比较，当前资料未确认跟踪或广义关联，不能排除竞争。"


def _parallel(first, second, left, right):
    return f"{first}资料写明「{left['text']}」。{second}资料写明「{right['text']}」。"


def _contrast(pack, a, b):
    covered = set()
    for code, row in contrasts(pack, a, b):
        covered.add(code)
        yield row
    for left, _, reason, item in difference_rows(pack, a, b, covered):
        first, second = ("我品", "对方") if left == a else ("对方", "我品")
        pair = item["evidence"] or {}
        if item.get("state") == "依据待核":
            yield reason, "本项对照依据待核，暂不判断双方差异。"
            continue
        if ref := item.get("reference"):
            if ref["status"] == "暂不作同题比较":
                yield reason, "复核未确认双方围绕同一利益，保留各自资料待核。"
                continue
            status = ("同一选择标准下回查双方销售资料，购买理由尚未逐项复核。"
                      if "review" not in ref else "两次独立核读厂家资料，" + ref["status"] + "，效果待核。")
            yield reason, status + _parallel(first, second, ref["left"], ref["right"])
            continue
        if not pair and item.get("state") in ("未排入", "未召回"):
            yield reason, ("此项尚未安排双方复核。" if item["state"] == "未排入"
                           else "此项尚未找到可供核对的对应材料。")
            continue
        text = DECISION[item["decision"]] + "。"
        for side, label in (("left", first), ("right", second)):
            if pair.get(side):
                text += f"{label}资料写明「{pair[side][0]['text']}」。"
            else:
                text += f"{label}缺少可比引文。"
        yield reason, text


def _pair_context(snap, a, b):
    pack = snap.category_pack
    rows = list(_contrast(pack, a, b))
    body = _directions(pack, a, b)
    if not rows:
        body += "本版没有这对型号的逐项对照，按各自资料比较，不能认定某方独有。"
    if not any("资料写明" in text for _, text in rows):
        axes = shared_material(pack, a, b)
        if axes:
            key = max(axes, key=lambda k: sum(bool(x["reasons"]) for x in axes[k]))
            rows.insert(0, (pack.drivers[key], "另按共同选择标准回查，效果待核。"
                            + _parallel("我品", "对方", *axes[key])))
    return body, rows


def _source(snap, a, b=None):
    pack = snap.category_pack
    record = dict(edition=pack.edition, manifest_sha256=pack.digest, weeks=list(pack.weeks),
                  review_status=snap.choices.edition.review_status, sku=a)
    if pack.check_digest:
        record["comparison_review_sha256"] = pack.check_digest
    for sku in (a, b):
        if sku and sku in pack.cards:
            card = pack.cards[sku]
            record[sku] = {k: v for k, v in card.items() if k not in ("tracking", "evidence_scope")}
            record[sku]["themes"] = {k: pack.topics[k] for k in card["fields"]}
    if b:
        if linked := getattr(pack, "outcomes", {}).get((a, b)):
            record["outcomes"] = [v.model_dump(mode="json") for v in linked if not v.axis]
        record["shared_material"] = {k: list(pair) for k, pair in
                                     shared_material(pack, a, b).items()}
        record.update(peer=b, forward=_rank(pack, a, b), reverse=_rank(pack, b, a),
                      broad=_basis(pack, a, b), contrasts=pack.differences.get((a, b), {}),
                      reverse_contrasts=pack.differences.get((b, a), {}))
    return record


def _citation(doc, snap, evidence):
    return doc.cite("CG", "品类图 " + snap.category_pack.edition + " · 厂家资料与选购依据", evidence)


def enrich(snap, q, doc):
    pack = snap.category_pack
    if not pack:
        return doc
    a, b = q.own, getattr(q, "competitor", None)
    ref = _citation(doc, snap, _source(snap, a, b))
    if b:
        body, rows = _pair_context(snap, a, b)
        doc.add("指定比较的竞争关系", body, ref, confidence="conditional")
        doc.section("逐项核对厂家依据", "缺少对照不能判定产品没有该能力。", [ref], ("主张", "对照"), rows)
        if rows:
            doc.add(*rows[0], ref, confidence="conditional")
        doc.summary = body + doc.summary
    else:
        card = pack.cards.get(a)
        doc.add("产品在市场中的定位", _position(pack, card), ref, confidence="conditional")
        if card:
            rows = [(item["role"], item["text"], "、".join(pack.drivers[k] for k in item["factors"]
                    if k in pack.drivers) or "待核", "、".join(x["text"] for x in item["quotes"]) or "待核")
                    for item in card["reasons"].values()]
            doc.section("产品主张与依据", "厂家资料不能代替用户反馈和同条件实测。", [ref],
                        ("层次", "产品主张", "选择标准", "厂家依据"), rows)
    for sku in (a, b):
        if sku and (gap := _limits(pack.cards.get(sku))):
            doc.gap(name(snap.catalog.products[sku]) + "，" + gap)
    return doc


class Study(Record):
    version: Text
    scope: ProductScope
    analysis_id: Text
    category: dict[str, JsonValue]


def _related(snap, q, key, pool):
    pack = snap.category_pack
    forward = bool(q.own)
    show_main = q.view != "choices"
    show_broad = q.view in ("both", "choices")
    ranks, links, primary, incoming, extra = [], [], [], [], []
    for other in sorted(pool):
        a, b = (key, other) if forward else (other, key)
        out, back = _rank(pack, key, other), _rank(pack, other, key)
        ar, br = (out, back) if forward else (back, out)
        if show_main and any(x and x["rank"] <= q.top_n for x in (out, back)):
            def status(row, sku):
                if not row:
                    return "not_listed" if sku in pack.cards else "board_missing"
                return "matched" if row["rank"] <= q.top_n else "outside_top_n"

            ranks.append(dict(sku=other, own_rank=ar["rank"] if ar else None, competitor_rank=br["rank"] if br else None,
                              own_status=status(ar, a), competitor_status=status(br, b)))
            if out and out["rank"] <= q.top_n:
                primary.append(other)
            if back and back["rank"] <= q.top_n:
                incoming.append(other)
        if show_broad and (basis := _basis(pack, a, b)):
            links.append(dict(sku=other, basis=basis, own_to_competitor=(a, b) in pack.broad,
                              competitor_to_own=(b, a) in pack.broad))
            if not out and not back:
                extra.append(other)
    primary.sort(key=lambda sku: _rank(pack, key, sku)["rank"])
    order = list(dict.fromkeys(primary + incoming + [v["sku"] for v in links]))
    ranks.sort(key=lambda row: order.index(row["sku"]))
    return primary, incoming, extra, order, dict(rankings=ranks, choices=links)


def _request_context(q, catalog, pool, key, sections, evidence):
    from .relation_study import _match

    prompt = q.prompt.rsplit("本次问题为「", 1)[-1]
    subject = catalog.products[key]
    subjects = [subject.model]
    focus = "rankings" if re.search("竞品榜|榜单|上榜|原榜|排第|名次|排名|排在", prompt) else "relations"
    mentioned = [k for k in pool if _match(catalog.products[k], prompt)]
    if len(mentioned) > 1:
        raise RoutingError("请确认需要查询的另一款完整型号或授权编码。")
    if mentioned:
        other = mentioned[0]
        peer = catalog.products[other]
        subjects.append(peer.model)
        evidence["specified"] = {"sku": other, "model": peer.model}
        lines = []
        if q.view != "choices":
            for left, right, row in ((subject, peer, evidence["tracking"].get(other)),
                                     (peer, subject, evidence["reverse"].get(other))):
                position = f"列第{row['rank']}位" if row else "在本次查询范围内未见名次"
                lines.append(f"{name(left)}的主要跟踪名单中，{name(right)}{position}。")
        if other in evidence["broad_only"]:
            lines.append("两款只有广义关联。")
        sections.insert(0, ("指定两款", "".join(lines) or f"本次只核对与{name(peer)}的广义关联。"))
    channels = [c for c in ("平台电商", "专业电商") if c in prompt]
    if channels:
        sections.insert(0, ("渠道范围", "、".join(channels) + "未单独发布跟踪名单。以下为跨渠道的型号关系。"))
    return subjects, focus


def relations(snap, q, *, private=False):
    snap.check_current()
    pack, catalog = snap.category_pack, snap.catalog
    key = q.own or q.competitor
    pool = catalog.grant.competitors if q.own else catalog.grant.own
    require(key in (catalog.grant.own if q.own else catalog.grant.competitors), "机型超出授权")
    if q.own_skus:
        if not set(q.own_skus) <= pool:
            raise PermissionError
        pool = set(q.own_skus)
    primary, incoming, extra, order, details = _related(snap, q, key, pool)
    primary = _published_order(pack, catalog.grant, q, key, primary)
    product = catalog.products[key]
    role = "competitor" if q.own else "own"
    field = "related_competitors" if q.own else "related_own"
    card = pack.cards.get(key)
    period = f"{pack.weeks[-4]}–{pack.weeks[-1]}"
    sections = []
    def labels(ids):
        return "、".join(name(catalog.products[k]) for k in ids) or "当前范围未见"

    if q.view != "choices":
        for sku in primary:
            row = _rank(pack, key, sku)
            sections.append((f"第{row['rank']}位 · {name(catalog.products[sku])}", _tracking(pack, row)))
        group = "竞品" if q.own else "我品"
        sections.append(("反向跟踪", f"有{len(incoming)}款{group}将本款列为主要跟踪。{labels(incoming)}。"))
    if q.view in ("both", "choices"):
        sections.append(("广义关联", f"双向去重有{len(details['choices'])}款相关，其中{len(extra)}款仅有广义关联。"
                         + ("例如" + labels(extra[:3]) + "。" if extra else "")))
    if card:
        sections.append(("产品定位", _position(pack, card)))
    caveat = _limits(card) + "名单按机型划分，无法据此判定单一渠道的销量转移。"
    sections.append(("判断边界", caveat))
    headline = f"{name(product)} · {period} "
    if q.view == "choices":
        headline += f"广义关联共{len(details['choices'])}款。"
    elif card or key in getattr(pack, "market_tracking", {}):
        headline += f"授权范围内主要跟踪{len(primary)}款。"
    else:
        headline += "本款缺少跟踪画像。"
    evidence = _source(snap, key)
    if getattr(pack, "board_digest", None):
        evidence["board_sha256"] = pack.board_digest
    evidence.update(relations=details, primary=primary, incoming=incoming, broad_only=extra,
                    tracking={k: _rank(pack, key, k) for k in primary},
                    reverse={k: _rank(pack, k, key) for k in incoming},
                    models={k: name(catalog.products[k]) for k in dict.fromkeys(order + primary)})
    if private:
        refs = ("/category",)
        # The resolver can change the lookup direction after checking the grant.
        evidence["subject_role"] = "own" if q.own else "competitor"
        subjects, focus = _request_context(q, catalog, pool, key, sections, evidence)
        draft = Draft(headline=headline, subjects=subjects, focus=focus,
                      sections=[part(label, body, *refs) for label, body in sections], options=(),
                      checks=["建议逐款核对同一渠道的成交价、销量和市场份额。"],
                      answers=[follow("哪些产品把本款列为主要跟踪？", labels(incoming) if q.view != "choices"
                                      else "本次只查询广义关联。", *refs),
                               follow("哪些仅有广义关联？", labels(extra[:6]) if q.view in ("choices", "both")
                                      else "本次未展开广义关联。", *refs),
                               follow("可以判断销量被抢走了吗？", caveat, *refs)])
        full = Study(scope=snap.scope, version=snap.version, analysis_id=canonical_hash(evidence), category=evidence)
        return present(full, q, "CR-05", lambda *_: draft)
    subjects = primary if q.own and q.view != "choices" else order
    doc = Document("主要跟踪与广义关联", headline, Scope(category_code=q.category_code, weeks=pack.weeks[-4:]),
                   {field: [subject(catalog.products[k], role) for k in subjects], field + "_count": len(subjects)},
                   {"relations": details})
    ref = _citation(doc, snap, evidence)
    for label, body in sections:
        doc.add(label, body, ref, confidence="conditional")
    doc.section("本款主要跟踪", "保留本款原有顺序，反向跟踪单列。", [ref],
                ("型号", "跟踪依据"), sections[:len(primary)])
    if details["choices"]:
        doc.section("广义关联清单", "可与主要跟踪重叠。", [ref], ("型号", "类型"),
                    [(name(catalog.products[v["sku"]]), v["basis"]) for v in details["choices"]])
    if gap := _limits(card):
        doc.gap(gap)
    doc.next_checks.append("对照同渠道周成交，核对价差和份额变化。")
    return doc


def study(snap, data, q, question, build):
    a = q.own if question == "CR-06" else q.sku
    b = q.competitor if question == "CR-06" else None
    pack = snap.category_pack
    draft = build(data, q.prompt)
    sections = list(draft.sections)
    evidence = _source(snap, a, b)
    if b:
        from .pair_study import requested_topics

        body, rows = _pair_context(snap, a, b)
        sections.insert(0, part("指定比较的竞争关系", body, "/category"))
        topics = requested_topics(q.prompt)
        pair = focus_pair(pack.routes.get(a, ()), pack.routes.get(b, ()), q.prompt, topics)
        result = requested(pack, a, b, q.prompt)
        if result and draft.focus != "transactions":
            sections = [s for s in sections if "/own/demand" not in s.evidence_refs]
            sections.insert(1, part(*result, "/category/outcomes"))
            draft = draft.model_copy(update={"options": ()})
        elif pair and draft.focus != "transactions":
            left, right = pair
            evidence["requested"] = list(pair)
            common = set(left["axes"]) & set(right["axes"])
            if getattr(pack, "outcomes", {}).get((a, b)):
                common &= {k for k, v in evidence["shared_material"].items() if v == list(pair)}
            heading = "共同选择标准下的双方资料" if common else "分别回查双方卖点，适用口径待核"
            # Replace the default *selection* rows only. Keep dimensions, budget, trade
            # periods and subsequent warnings even if a passage mentions the same word.
            sections = [s for s in sections if "/own/demand" not in s.evidence_refs]
            gaps = topic_gaps(pair, q.prompt, topics)
            field = "label" if gaps else "title"
            summary = f"我品强调「{left[field]}」，对方强调「{right[field]}」。"
            if not common:
                summary += "两种说法涉及的对象或条件可能不同，先核实际用途，不能按宣传数字直接排名。"
            else:
                summary += "先按「" + pack.drivers[sorted(common)[0]] + "」核对双方方案。"
            sections[1:1] = [part("选购取舍", summary, "/category/requested"),
                             part(heading, _parallel("我品", "对方", left, right)
                                  + "厂家表述只能用于比较主张，实际效果仍需同条件验证。", "/category/requested")]
            if gaps:
                sections.append(part("比较范围", gaps + "。需另查同口径资料，不能据此认定缺少该能力。",
                                     "/category/requested"))
            if draft.focus == "selection":
                action = " ".join(f"建议用同一使用场景核对我品的「{left['label']}」和对方的「{right['label']}」，再决定首选。".split())
                draft = draft.model_copy(update={"options": (), "checks": tuple(dict.fromkeys((*draft.checks, action)))[:3]})
        elif not topics and draft.focus != "transactions":
            sections[1:1] = [part(label, line, "/category") for label, line in rows[:2]]
    elif question == "PR-05":
        sections.insert(0, part("所在市场与主打主题", _position(pack, pack.cards.get(a)), "/category"))
    elif question == "CI-04":
        core = [n.question.rstrip("。？?") for n in data.demand.needs if n.role == "核心选购因素"]
        if core:
            sections.insert(0, part("从本款核心主张看选购问题", "、".join(core)
                                    + "。这是产品定位给出的线索，实际购买动机待验证。", "/demand/needs", "/category"))
    for sku in (a, b):
        if sku and (gap := _limits(pack.cards.get(sku))):
            sections.append(part(name(snap.catalog.products[sku]) + " · 待核", gap, "/category"))
    updated = draft.model_copy(update={"sections": tuple(sections)})
    return present(data, q, question, lambda *_: updated, category_evidence=evidence)
