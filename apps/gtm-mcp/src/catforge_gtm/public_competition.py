"""Public CR-05 / CR-07 views reuse the expert's directed links and channel reviews."""
from .analysis import Report
from .business_performance import read_business_performance
from .catalog import Selector
from .competition_brief import _alternative, _basis, _price, _state, relationships
from .impact import Impact
from .manager_brief import movement, name
from .own_competitors import OwnCompetitors
from .public_contract import Scope
from .public_report import Document, change, pct, price, qty, shares, subject, trading_scope


def _links(data):
    forward = isinstance(data, OwnCompetitors)
    if forward:
        choices = data.choices.rows if data.choices else ()
        ranks = data.rankings.rows if data.rankings else ()
    else:
        choices = getattr(data, "matches", ())
        board = data if isinstance(data, Report) else data.rankings
        ranks = board.comparisons if board else ()

    def other(r):
        return subject(r.competitor, "competitor") if forward else subject(r.own, "own")

    def rank(d):
        return d.pair.rank if d.status == "matched" and d.pair else None

    peers = {other(r).sku: other(r) for r in choices}
    positions = []
    for r in ranks:
        a, b = r.own_to_competitor, r.competitor_to_own
        if "matched" in (a.status, b.status):
            peer = other(r)
            peers[peer.sku] = peer
            positions.append(dict(sku=peer.sku, own_rank=rank(a), competitor_rank=rank(b),
                                  own_status=a.status, competitor_status=b.status))
    info = dict(rankings=positions,
                choices=[dict(sku=other(r).sku, basis=_basis(r), own_to_competitor=bool(r.own_to_competitor),
                              competitor_to_own=bool(r.competitor_to_own)) for r in choices])
    if isinstance(data, Impact) and data.coverage:
        info.update(data.coverage.model_dump())
    if ranks and not forward:
        info["missing_own_boards"] = sum(r.own_to_competitor.status == "board_missing" for r in ranks)
    return tuple(peers.values()), info


def relations(data):
    peers, links = _links(data)
    key = "related_competitors" if isinstance(data, OwnCompetitors) else "related_own"
    doc = Document(data.report.title, data.summary, Scope(category_code=data.scope.category_code),
                   {key: peers, key + "_count": len(peers)}, {"relations": links})
    ref = doc.cite("R", "已授权的双向选购关系与指定范围原榜", [data.version, links])
    lines = relationships(data)
    doc.add("竞争范围", lines[0], ref, confidence="coverage")
    if peers:
        doc.add("关联机型", "、".join(name(p) for p in peers[:5]) + (" 等" if len(peers) > 5 else ""), ref)
    doc.section("选购条件与榜单方向", "\n\n".join(lines), [ref])
    doc.next_checks.append(data.report.focus)
    doc.partial = data.status != "ok"
    doc.gaps.extend(data.gaps)
    for item in data.follow_ups:
        doc.ask(item.question, item.answer, ref)
    return doc


def _signal(doc, item, peer, ch, row, weeks):
    own, review = item.own, row.review
    ref = doc.cite(f"D{len(doc.sources)}", f"{name(own)} × {name(peer)} · {ch}同周成交", row)
    state = {"watch": "triggered", "unavailable": "insufficient_data",
             "no_sustained_signal": "not_triggered"}[row.pressure]
    signal = dict(sku=own.sku, channel=ch, state=state,
                  comparisons=[c.model_dump(exclude={"evidence_ids"}) for c in row.comparisons if c.week in weeks])
    doc.details["signals"].append(signal)
    label = f"{name(own)} · {ch}"
    if state == "insufficient_data":
        signal["reason"] = "missing_weeks"
        missing, undefined = [], []
        if review:
            for p, facts in ((own, review.own), (peer, review.competitor)):
                points = {x.week: x for x in facts.weeks}
                if any(w not in points or points[w].units is None for w in weeks):
                    missing.append(name(p))
                elif any(points[w].average_cny is None for w in weeks):
                    undefined.append(name(p))
            signal.update(own_units=review.own.recent.current.units, competitor_units=review.competitor.recent.current.units)
        if missing:
            doc.gap(f"{ch}的{'、'.join(missing)}缺少连续三周的可比成交，不能判断压力。")
        if undefined:
            if not missing:
                signal["reason"] = "undefined_price"
            doc.gap(f"{ch}的{'、'.join(undefined)}存在零销量或缺销额周，均价不可算。")
        if not missing and not undefined:
            doc.gap(f"{label}没有连续三周可比记录。")
        return ref, f"{ch}成交资料不足"
    if not review:
        doc.gap(f"{label}缺少四周对照。")
        return ref, f"{ch}仅可判断三周压力"
    own_t, peer_t = review.own, review.competitor
    a, b = own_t.recent, peer_t.recent
    signal.update(own_units=a.current.units, competitor_units=b.current.units)
    gap = [review.previous_own_premium_cny, review.current_own_premium_cny,
           change(own_t.latest.current.average_cny, peer_t.latest.current.average_cny)]
    signal["average_gap_cny"] = gap
    market = review.reference
    rows = [("我品减竞品均价", *map(price, gap))]
    for who, t in (("我品", own_t), ("竞品", peer_t)):
        rows.append((who + "销量", *(qty(p.units) for p in (t.recent.previous, t.recent.current, t.latest.current))))
    narrative = f"我品{movement(a)}。竞品{movement(b)}。"
    if market:
        own_path, other_path = shares(market.own_units), shares(market.peer_units)
        signal.update(basis="fixed_8w", members=market.count, own_unit_share_pct=own_path,
                      competitor_unit_share_pct=other_path)
        rows.extend([("我品销量份额", *map(pct, own_path)), ("竞品销量份额", *map(pct, other_path))])
        narrative += f"{market.market}固定 {market.count} 款销量变化 {pct(market.growth_pct)}。"
    else:
        doc.gap(f"{label}没有完整的固定样本，不能估计份额变化。")
    doc.section(label + " · 低价是否形成持续压力", narrative + _state(row) + "。",
                [ref], ("指标", "前四周", "近四周", "末周"), rows)
    verdict = "出现连续压力信号" if state == "triggered" else "暂未出现连续压力信号"
    if b.average_change_cny is not None and b.average_change_cny < 0:
        if b.units_growth_pct is not None:
            verb = "下降" if b.units_growth_pct < 0 else "增长" if b.units_growth_pct > 0 else "持平"
            verdict = f"竞品成交均价下降，同期销量{verb}，" + verdict
    return ref, f"{ch}{verdict}"


def dynamics(snapshot, data, channel):
    peer = data.relations.competitor
    peers, links = _links(data.relations)
    doc = Document(name(peer) + " · 竞品价格与销量影响", data.summary, Scope(category_code=data.scope.category_code),
                   dict(related_own=peers, related_own_count=len(peers)), dict(relations=links, signals=[]))
    r = doc.cite("R", "两向选购关系、选购条件及榜单覆盖", [data.version, links])
    lines = relationships(data.relations)
    choice = links["choices"][0] if len(links["choices"]) == 1 else None
    if choice and links.get("covered_own"):
        direction = ("两款互列备选" if choice["own_to_competitor"] and choice["competitor_to_own"]
                     else "我品将竞品列为备选" if choice["own_to_competitor"] else "竞品将我品列为备选")
        doc.add("竞争关系", f"已覆盖 {links['covered_own']} 款我品，其中 1 款有选购关联，{direction}。"
                + choice["basis"].partition("。")[2], r, confidence="coverage")
    else:
        doc.add("竞争关系", lines[0], r, confidence="coverage")
    doc.section("为什么进入同一张选购清单", "\n\n".join(lines), [r])
    observations = [(p, ch, row) for p in data.products for ch, row in p.channels.items()
                    if not channel or channel == ch]
    observations.sort(key=lambda item: ({"watch": 0, "no_sustained_signal": 1, "unavailable": 2}[item[2].pressure],
                                        not item[0].matches_choices))
    channels = sorted({ch for _, ch, _ in observations})
    messages = []
    rule = "连续三周内，我品减竞品销量、竞品减我品均价这两个差值每周都下降，才提示持续压力。"
    for i, (item, ch, row) in enumerate(observations):
        ref, description = _signal(doc, item, peer, ch, row, data.weeks[-3:])
        label = name(item.own)
        if i < 3:
            messages.append(f"{label}，{description}" if len(peers) > 1 else description)
            if row.pressure != "unavailable" and row.review:
                review = row.review
                line = (f"近四周销量变化，我品 {pct(review.own.recent.units_growth_pct)}，"
                        f"竞品 {pct(review.competitor.recent.units_growth_pct)}。")
                if review.reference:
                    path = shares(review.reference.peer_units)
                    line += f"固定样本中竞品销量份额 {pct(path[0])} → {pct(path[1])}。"
                doc.add(f"{label} · {ch}", line, ref, confidence="conditional")
        if i == 0 and row.review:
            review = row.review
            doc.scope = trading_scope(data.scope.category_code, channels, review.own.recent, signal=data.weeks[-3:])
            doc.ask(f"{ch}能认定竞品抢走销量吗？", f"{name(peer)}{movement(review.competitor.recent)}。"
                    f"{_state(row)}。{rule}仍需转单证据。", ref)
            if review.reference:
                path = " → ".join(map(pct, shares(review.reference.own_units)))
                doc.ask(f"{label}的份额恢复了吗？", f"{ch}固定 {review.reference.count} 款，"
                        f"销量份额前四周、近四周、末周为 {path}。{_state(row)}。", ref)
            alternative = _alternative(snapshot, item.own.sku, peer.sku, ch)
            if alternative:
                h = doc.cite("H", "同渠道直接竞品成交对照", [data.version, item.own.sku, alternative])
                doc.ask("还有哪款值得一起核查？", alternative, h)
                doc.section("同时核查的直接竞品", alternative, [h])
    if messages:
        prefix = f"反查指向 {name(peers[0])}。" if len(peers) == 1 else f"共关联 {len(peers)} 款我品。"
        doc.summary = prefix + "。".join(messages) + "。"
    else:
        doc.gap("当前范围缺少关联机型或可比成交，未命中不能排除竞争。")
    perf = read_business_performance(snapshot, Selector(role="competitor", value=peer.sku))
    q = doc.cite("O", "同链接报价及厂家资料变化", [perf.offers, data.quote_changes, data.copy_changes])
    quote = _price(data, perf)
    doc.section("报价和成交要分开看", quote + f"可核厂家资料变化 {len(data.copy_changes)} 条。", [q])
    doc.ask("为什么报价不能当作成交价？", quote, q)
    doc.ask("哪些产品有直接的选购关系？", " ".join(lines[:2]), r)
    doc.gap("没有顾客转单证据，不能将销量变化归因于竞品。", partial=False)
    doc.next_checks.append("先核对同渠道的可购价格、库存和活动权益，下一完整周复查销量和价差。" if messages
                           else "先补齐关系范围与可比周成交。")
    return doc
