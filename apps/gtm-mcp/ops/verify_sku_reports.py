"""Offline acceptance on an already authorised Snapshot. No connection or publication."""
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from catforge_gtm.catalog import canonical_hash, require
from catforge_gtm.public_contract import Competition
from catforge_gtm.public_experts import _prepare
from catforge_gtm.public_legacy import IMPACT
from catforge_gtm.sku_competition import Study


def check(snapshot, report):
    """Recount from the ledger and quote store, independent of rendered conclusions."""
    book = report.price_volume_analysis
    own, *peers = report.products
    units = {u.label for u in own.core if u.level == "结果"}
    require(own.sku in snapshot.catalog.grant.own and all(
        p.sku in snapshot.catalog.grant.competitors for p in peers), "未授权")
    require(len(peers) == len(report.competitor_roles) == len(book.trades) - 1, "机型数量不一致")
    proof = report.evidence_index
    for product, trade in zip(report.products, book.trades, strict=True):
        s = product.sku
        require(trade.sku == s, "量价混款")
        raw = {r.week: r for r in snapshot.catalog.retail.get(s, ()) if r.channel == book.channel}
        for weeks, volume, price in ((book.weeks[:4], trade.previous, trade.previous_price),
                                     (book.weeks[4:], trade.current, trade.price)):
            rows = [raw[w] for w in weeks if w in raw]
            totals = []
            for field in ("quantity", "amount"):
                numbers = [getattr(r, field) for r in rows if getattr(r, field) is not None]
                totals.append(sum(numbers) if len(numbers) == 4 else None)
            q, amount = totals
            avg = (amount / q).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if q and amount is not None else None
            require((q, avg) == (volume, price), "周表复算不一致")
        allowed = {(v.evidence_id.split("/")[-1], v.value, h)
                   for v in snapshot.category_pack.decision_sources[s] for path in v.links for h in path.reasons}
        for p in proof.values():
            if p.sku == s:
                require(p.quotes and all((k, text, p.reason) in allowed
                        for k, text in zip(p.quotes, p.passages, strict=True)), "引文错款或未授权")
        for u in (*product.core, *product.operations):
            require(u.evidence and all(proof[k].sku == s for k in u.evidence), "结果证据错款")
    for role, peer in zip(report.competitor_roles, peers, strict=True):
        require(role.sku == peer.sku, "角色错款")
        for anchor, target, matches in ((own, peer, role.forward), (peer, own, role.reverse)):
            for u, m in zip(anchor.core, matches, strict=True):
                require(u.label == m.label and all(proof[k].sku == target.sku for k in m.evidence), "方向错误")
                if m.state in ("主打", "具备"):
                    require(m.evidence and set(u.conditions) <= set(m.conditions), "条件越界")
                    require(any(proof[k].basis in ("原句", "图谱解释") and
                                (m.state != "主打" or proof[k].prominence == "核心") for k in m.evidence), "越级")
    selling = report.selling_point_analysis
    require(units == {v.label for v in selling.values} == {u for b in selling.bundles for u in b.labels}
            and len(units) == selling.unique
            and abs(sum(b.credit for b in selling.bundles) - len(units)) < Decimal("0.000001"), "重复核算")
    if report.context:
        authorised = {p.sku for p in report.products}
        require(set(report.context.specifications) == authorised, "参数范围不符")
        for sku, specs in report.context.specifications.items():
            sources = {(r.field, r.evidence_id, r.value.strip(), r.boundary or "")
                       for r in snapshot.category_pack.decision_sources.get(sku, ()) if r.kind == "parameter"}
            require(all((r.field, r.source, r.value, r.boundary) in sources for r in specs), "参数错款或越界")
        for c in report.context.contrasts:
            values = report.context.specifications
            require(c.own in values[own.sku] and c.sku in authorised - {own.sku} and c.peer in values[c.sku]
                    and c.own.unit == c.peer.unit and c.own.field == c.peer.field
                    and c.own.boundary == c.peer.boundary, "参数口径不一致")
        for offer in report.context.growing_range:
            allowed = {(r.evidence_id, r.value) for r in snapshot.category_pack.decision_sources[offer.trade.sku]
                       if r.kind == "claim" and r.links}
            require(set(offer.passages) <= allowed, "组外引文错款")
        for alt in (*report.context.alternatives, *(o.trade for o in report.context.growing_range)):
            require(alt.sku in snapshot.catalog.grant.competitors - authorised, "榜外观察越界")
            actual = sorted((r for r in snapshot.catalog.retail[alt.sku]
                             if r.channel == book.channel and r.week in book.weeks), key=lambda r: r.week)
            require(tuple(r.week for r in actual) == book.weeks and
                    tuple(r.quantity for r in actual[4:]) == alt.weekly and
                    sum(alt.weekly) == alt.current and sum(r.quantity for r in actual[:4]) == alt.previous and
                    (sum(r.amount for r in actual[4:]) / alt.current).quantize(Decimal(".01"), ROUND_HALF_UP)
                    == alt.price, "榜外成交复算不一致")
    if report.business:
        biz = report.business
        require({o.sku for o in biz.market} == {p.sku for p in peers}, "跟踪对象不符")
        if biz.rivals:
            require({r.sku for r in biz.rivals} == {p.sku for p in peers}, "角色范围不符")
        for d in biz.decisions:
            require(d.evidence and {proof[k].sku for k in d.evidence} == set(d.subjects)
                    and set(d.subjects) <= {p.sku for p in report.products}, "结论引文越界")
    return len(proof)


def replay(snapshot):
    """Select channel by most complete weeks, then name. No ranking on quality of output."""
    weeks = snapshot.weekly_edition.weeks[-8:]
    roster = snapshot.catalog.grant.own | snapshot.catalog.grant.competitors
    channels = Counter(r.channel for sku in roster for r in snapshot.catalog.retail.get(sku, ())
                       if r.week in weeks and r.quantity is not None and r.amount is not None)
    for sku in sorted(snapshot.catalog.grant.own):
        counts = Counter(r.channel for r in snapshot.catalog.retail.get(sku, ())
                         if r.week in weeks and r.quantity is not None and r.amount is not None)
        if not channels:
            yield dict(sku=sku, status="no_channel")
            continue
        pool = counts or channels
        ch = min(pool, key=lambda key: (-pool[key], key))
        code = snapshot.scope.category_code
        query = Competition(own=sku, category_code=code, channel=ch, view="sku_report", detail="full")
        def run():
            result = _prepare({code: snapshot}, IMPACT, query, "offline-acceptance")
            if not isinstance(result, tuple):
                return result.status, None, None
            data = result[0]
            require(len(data["report"].sections) == 8, "缺章节")
            return data["status"], data["data"]["sku_report"], result[2]
        status, payload, digest = run()
        if not payload:
            yield dict(sku=sku, status=status)
            continue
        x = Study.model_validate(payload)
        proofs = check(snapshot, x)
        require((status, payload, digest) == run(), "相同输入重复执行结果不同")
        yield dict(sku=sku, channel=ch, status=status, count=len(x.competitor_roles), claims=proofs,
                   own_weeks=counts[ch], version=snapshot.version, graph=x.graph_version,
                   board=x.board_version, weekly=snapshot.weekly_edition.version,
                   exact=x.selling_point_analysis.unique,
                   axes=sum(u.level == "维度" for u in x.products[0].core),
                   unresolved=x.products[0].unresolved, missing=any(t.missing for t in x.price_volume_analysis.trades),
                   sha256=canonical_hash(payload))
