"""BA-06. Choose one reversible test and retain the observations behind it."""

from typing import Literal

from .business_watch import SiblingCheck, Watch, sibling_check, watch
from .catalog import Record, Selector, Text
from .demonstration import demonstration
from .evidence_scope import intact, restricted, scope_for


class Proof(Record):
    code: Text
    ref: Text | None = None
    standard: Text | None = None
    point: Text | None = None
    benefit: Text
    quote: Text
    evidence_id: Text
    comparison: Text | None
    criteria: tuple[Text, ...]


class Priority(Record):
    watch: Watch
    sibling_check: SiblingCheck | None
    channel: Text | None
    action: Literal["hold", "copy_test", "price_test"]
    proof: Proof | None
    proof_use: Literal["draft", "internal", "analysis"] | None = None
    choice: Text
    basis: Text
    verify: Text


def core_proofs(pack, sku, peer=None):
    """A missing contrast never means an exclusive feature."""
    card = pack.cards.get(sku)
    if not card or restricted(card):
        return []
    scope = scope_for(card)
    differences = pack.differences.get((sku, peer), {})
    leads = {h for field in card["fields"].values() if field["level"] == "lead" for h in field["reasons"]}
    proofs = []
    for code, item in card["reasons"].items():
        if item["role"] != "核心" or not item["standards"] or (scope and code not in scope["priority"]):
            continue
        # A held edge is local. Use only a separate direct path for the same
        # reason, standard and original source. Never promote the held edge.
        allowed = None
        if scope or "held" in card["limits"]:
            allowed = [r for r in pack.routes.get(sku, ()) if r["sku"] == sku
                       and (not scope or intact(scope, r["standard"], r["point"]))
                       and isinstance(r["reasons"], list) and code in r["reasons"]
                       and r["standard"] in item["standards"] and r["ref"] in item["refs"]]
        quote = next((q for q in item["quotes"] if q.get("text") and q.get("evidence_id") and
                      (allowed is None or any(r["evidence_id"] == q["evidence_id"] and q["text"] in r["text"]
                                              and q.get("ref", r["ref"]) == r["ref"]
                                              for r in allowed))), None)
        if not quote:
            continue
        row = differences.get(code, {})
        pair = row.get("evidence") or {}
        decision = row.get("decision") if pair.get("left") and pair.get("right") else None
        ref = row.get("reference") or {}
        selected = next((r for r in allowed or () if r["ref"] == quote.get("ref")
                         and r["evidence_id"] == quote["evidence_id"] and quote["text"] in r["text"]), {}) if scope else {}
        if not decision and ref.get("review") and ref["left"] in pack.routes.get(sku, ()):
            decision = {"同一主要利益": "common", "部分利益相通": "partial"}.get(ref["status"])
            if decision:
                # Comparisons retain a complete paragraph. Only the linked passage
                # is reusable for a message, even within one evidence_id.
                left = ref["left"]
                fragment = next((q for q in item["quotes"] if q.get("ref") == left["ref"]
                                 and q["evidence_id"] == left["evidence_id"] and q["text"] in left["text"]), None)
                if (fragment and code in left["reasons"] and left["standard"] in item["standards"]
                        and left["sku"] == sku and (allowed is None or left in allowed)):
                    quote, selected = fragment, left
                else:
                    decision = None
        criteria = tuple(pack.drivers[k] for k in item["factors"] if k in pack.drivers)
        proofs.append(Proof(code=code, benefit=item["text"], quote=quote["text"], evidence_id=quote["evidence_id"],
                            ref=quote.get("ref"), standard=selected.get("standard"), point=selected.get("point"),
                            criteria=criteria, comparison=decision))
    return sorted(proofs, key=lambda p: (p.code not in leads, p.comparison not in ("partial", "reported_rate"),
                                         not p.criteria, p.comparison == "common", p.code))


def _proof_use(snapshot, sku, proof, proofs):
    """A decision may only use the same question, reason and quote as the copy review."""
    from .definition import read_product_definitions
    from .demand import read_consumer_demands
    from .message_strategy import MessageFocus, build_message_strategy

    if sku not in snapshot.knowledge.profiles or not snapshot.catalog.grant.evidence:
        return "analysis"
    selectors = [Selector(role="own", value=sku)]
    definition = read_product_definitions(snapshot, selectors, version=snapshot.version)[sku]
    demand = read_consumer_demands(snapshot, selectors, version=snapshot.version)[sku]
    review = build_message_strategy(definition, demand, message_focus=MessageFocus(), proofs=proofs)
    use = "analysis"
    for message in review.messages:
        for route in message.routes:
            if proof.point and (proof.point != message.point.code or proof.standard != route.need_node):
                continue
            if not any(proof.code in anchor.reasons and anchor.evidence_id == proof.evidence_id
                       and anchor.ref == proof.ref and anchor.excerpt == proof.quote for anchor in route.anchors or ()):
                continue
            if (route.use == "draft" and message.action == "lead" and route == message.routes[0]
                    and route.benefits[0].code == proof.code and message.proposed_angle == proof.benefit):
                return "draft"
            if route.use in ("draft", "internal"):
                use = "internal"
    return use


def _order(row):
    market = row.market
    if not market:
        return (4, 0, 0, row.channel)
    # Persistent weakness takes precedence over recovered losses. No channel addition.
    order = ("investigate", "mixed", "rebound", "resilient", "unknown")
    return (order.index(market.signal), market.revenue.gap or 0, market.units.gap or 0, row.channel)


def _timing(panel, sku):
    if not panel or sku not in panel.included:
        return "", False
    cells = panel.series[sku]
    now = cells[len(cells)//2:]
    others = [t.units - c.units for t, c in zip(panel.totals[-len(now):], now)]
    if not sum(others):
        return "", False
    interrupted = all(c.units > 0 for c in cells[:-len(now)]) and any(
        c.units == 0 and rest > 0 for c, rest in zip(now, others))
    return f"组内其余款末周占比{100*others[-1]/sum(others):.2f}%。", interrupted


def choose(snapshot, subject, observed: Watch, channels, inputs=None) -> Priority:
    pack = snapshot.category_pack
    target = min(channels, key=_order, default=None)
    channel = target.channel if target else None
    current = next((r for r in observed.channels if r.channel == channel), None)
    peer = current.ordered[0] if current and current.ordered else None
    proofs = core_proofs(pack, observed.sku, peer.sku if peer else None)
    proof = proofs[0] if proofs else None
    proof_use = None
    sibling = sibling_check(snapshot, subject, current) if target and not target.sibling else None

    def result(action, choice, basis, verify):
        return Priority(watch=observed, channel=channel, action=action, proof=proof, proof_use=proof_use,
                        sibling_check=sibling,
                        choice=choice, basis=basis, verify=verify)

    market = target.market if target else None
    if not market or market.signal == "unknown":
        return result("hold", "下周先不动价格和卖点，只补齐成交与市场对照。",
                      "缺少同渠道完整量额或可比份额，不能区分市场波动和本款变化。",
                      "补齐前后各四周和末周的同口径成交与固定名单，再判断量额份额是否落后。")
    gap = market.revenue.gap
    basis = {"investigate": "量额份额均回落，末周仍未全部恢复",
             "mixed": "末周仍有份额低于基线，走势不一致",
             "rebound": "近四周有份额回落，末周量额份额均已恢复",
             "resilient": "近四周和末周量额份额均不低于基线"}[market.signal]
    basis = f"{channel}{basis}。"
    if gap is not None:
        basis += f"按前四周份额推算，近四周相对销额差{gap:+,.2f}元。"
    panel = next((p for p in inputs.panels if p.channel == channel), None) if inputs else None
    timing, interrupted = _timing(panel, observed.sku)
    if interrupted:
        return result("hold", f"先核对{channel}本款零成交周的可售记录。",
                      basis + timing + "本款此前连续成交，组内其他款同期仍有成交。不能据此认定断货。",
                      "如果可售条件正常，转查相对表现。只有确认本款不可售才先解决供货。")
    concentrated = current and current.subject.current.units and current.latest_units is not None and (
            current.latest_units * 2 >= current.subject.current.units or current.active_weeks < 2)
    if concentrated:
        basis += f"成交集中，末周{current.latest_units:,}台，四周{current.subject.current.units:,}台。" + timing
    if sibling:
        return result("hold", f"下周先不调价也不改主张，只核对{channel}本款与{sibling.model}的选购分工。",
                      basis + sibling.detail,
                      "核对同渠道同权益下的配置、导购推荐和在售变化。跟踪两款各自转化和合计成交，"
                      "若只在两款间挪量且合计不增，不扩大单款促销。")
    if concentrated:
        return result("hold", f"先复核{channel}下一个完整周的相对表现。", basis,
                      "成交集中不能确定供货异常。若相对弱势延续，按同渠道主力对照复核购买理由和成交条件。")
    if market.signal in ("investigate", "mixed"):
        if (market.signal == "investigate" and peer and peer.active_weeks >= 2 and peer.near and peer.shared
                and peer.previous_gap is not None
                and peer.gap > max(0, peer.previous_gap) and peer.change.previous.units > 0
                and peer.change.current.units > peer.change.previous.units
                and current.subject.current.units < current.subject.previous.units):
            return result("price_test", f"下周只在{channel}做小范围价格对照，卖点和其他渠道不动。",
                          basis + f"与共同主打的{peer.model}相比，本款溢价扩大或转正，双方销量反向变化。"
                          "这是试价线索，不能证明转单。先核实同链接库存、权益、成本和毛利底线，条件不齐维持原价。",
                          "同渠道同流量随机分组，固定页面与权益，保留原价组。下周先查每访客销额与毛利，"
                          "触及底线立即撤回。满四周未同时改善或样本不足，恢复原价。")
        counter = ("本款均价并不更高。" if peer and peer.active_weeks >= 2 and peer.gap <= 0 else
                   "目前没有足够依据把变化归到价差或页面表达。")
        return result("hold", f"下周先不动价格和卖点，复核{channel}相对表现。",
                      basis + counter + "未确认可售及权益差异，不归因。",
                      f"下一完整周对照{channel}原固定名单，量额份额均回到前四周基线则继续观察。"
                      "若仍落后且供货权益无异常，再核对价差和转化漏斗。")
    if proof and current and current.subject.current.units:
        proof_use = _proof_use(snapshot, observed.sku, proof, proofs)
        if proof_use == "internal":
            return result("hold", f"下周保持{channel}原价和原首屏，只做内部样机核验。",
                          basis + f"厂家原文「{proof.quote}」可供核对，尚未通过同题首位主张审核。",
                          "对照样机和原文记录适用条件，确认同一场景的目标客群和首位主张后再评估试验。"
                          "未核实前不投放，不推断转化提升。")
        if proof_use != "draft":
            return result("hold", f"下周保持{channel}原价和原首屏，先核对依据。",
                          basis + "购买理由缺少可用于首屏的同题依据。", "补核本款原文、配置及适用范围，核实前不投放。")
        criterion = "、".join(proof.criteria[:2]) or proof.benefit
        return result("copy_test", f"下周只在{channel}试改首屏，先讲“{proof.benefit}”，保持原价。",
                      basis + f"暂不支持普降。围绕{criterion}，先核对本款配置及厂家资料「{proof.quote}」。"
                      + demonstration(proof.benefit, criterion) + "实物与资料不符则不投放。",
                      "同渠道、同价、同权益随机分流，新旧首屏对照一完整周。以成交转化率为主，"
                      "用加购率定位变化，每访客销额不得下降。未改善、样本不足或销额受损则保留原版。")
    return result("hold", f"下周先不动，跟踪{channel}份额。", basis + "没有足够的首屏试验依据或有效成交基数。",
                  "下一完整周复核同名单量额份额，任一项低于前四周基线则重查供货、价差与页面依据。")


def priority(snapshot, subject, channels, inputs=None):
    observed = watch(snapshot, subject)
    if not observed:
        return None
    plan = choose(snapshot, subject, observed, channels, inputs)
    snapshot.check_current()
    return plan
