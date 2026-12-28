"""Single deterministic CR-05 calculation shared by the factory and refresh jobs."""
from collections import Counter
from dataclasses import dataclass

from intake import require
from peer_board import Inputs, Review, verify, ratio
from peer_budget import apply_budget, evaluate
from peer_market import review_market
from run import fingerprint


@dataclass
class Result:
    board: dict
    verification: dict
    evidence: dict
    review: dict


def inspect(rv, board, allowed, after):
    """Check the actual visible trio after overrides and market substitutions."""
    from tools.metric_graph.sources import _key
    brands = {s: _key(rv.nodes.get(s, {}).get("brand") or rv.data["attributes"][s]["brand_name"])
              for s in allowed}
    flags, counts = {}, Counter()
    for k in sorted(allowed):
        a = rv.products[k]
        top = [r["sku"] for r in board["main"][k][:3]]
        require(brands[k] and all(brands[k] != brands[j] and not (a.own and rv.products[j].own)
                                  for j in top), "前三存在同品牌或本品互选 " + k)
        issues, alternatives = [], {}
        if len({brands[j] for j in top}) == 1:
            issues.append("单一品牌")
        if any(a.brands & rv.products[j].brands for j in top):
            issues.append("登记品牌与子品牌有交集")
        for j in top:
            b = rv.products[j]
            price, size = ratio(a.price, b.price), ratio(a.scale, b.scale)
            if a.use != b.use or a.form != b.form:
                issues.append("形态或用途")
            if not size or size > 1.3:
                issues.append("规格待核")
            if not price:
                issues.append("价格待核")
            elif price > 1.3:
                issues.append("两倍及以上" if price >= 2 else "价格差距")
                others = [s for s in top if s != j]
                closer = []
                for t in sorted(allowed - {k, *top}):
                    gap = ratio(a.price, rv.products[t].price)
                    if gap and gap < min(price, 2) and evaluate(rv, k, t, others, j)[0]:
                        closer.append((gap, t))
                if closer:
                    alternatives[j] = [s for _, s in sorted(closer)[:3]]
                    issues.append("可复核近价机型")
        if after[k]["proposed"] != top and after[k]["stable"]:
            issues.append("反向验证建议调整")
        if issues:
            flags[k] = dict(top=top, issues=sorted(set(issues)), alternatives=alternatives)
            counts.update(set(issues))
    return dict(subjects=len(allowed), counts=dict(counts), review=flags,
                rules_sha256=fingerprint(rv.rule), board_sha256=fingerprint(board), model_calls=0)


def calculate(data: Inputs, allowed, selections=None, market=None, *, reviewer=None):
    from tools.graph_refresh.board_decisions import apply_selections
    rv = reviewer or Review(data)
    selections = selections or {}
    board, first = rv.publish(allowed)
    reviewed = apply_selections(rv, board, selections, allowed)
    budget = apply_budget(rv, board, allowed, selections)
    evidence, audit = {}, {}
    if market is not None:
        records, overrides = market()
        rv, evidence, audit = review_market(data, board, allowed, selections, records, overrides)
        allowed = allowed.union(evidence)
    verify(board, data["graph"], allowed)
    after = rv.audit(board["main"])
    quality = inspect(rv, board, allowed, after)
    return Result(board, dict(before=first, after=after, reviewed=reviewed,
                              budget=budget, quality=quality), evidence, audit)
