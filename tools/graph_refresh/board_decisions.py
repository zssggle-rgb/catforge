"""Replay explicitly approved product comparisons independently of commercial ballots."""
from pathlib import Path

from tools.metric_graph.sources import configuration, export_sql, identities, read_extract, require
from tools.metric_graph.weekly import observations
from .sources import pg


def query_members(site, code, approved, allowed, data, release, run):
    """Read only approved identities outside the complete-profile grant. Never create profiles."""
    from intake import read
    from weekly_inputs import pinned

    pending = approved.keys() - allowed
    if not pending:
        return {}, []
    cfg = configuration(code)
    src = Path(release["path"]).with_name("metric-weekly.json")
    weeks = read(src, pinned(release)["metric_weekly_sha256"])["edition"]["weeks"]
    capture = run / f"query-{code}.jsonl"
    with capture.open("xb") as stream:
        stream.write(pg(site, export_sql(cfg, weeks, models=pending)))
    raw = read_extract(capture, cfg)
    roster = identities(raw)
    require(roster.keys() == pending and raw.weeks == weeks, "批准的机型或观测周次发生变化")
    members = {}
    for key, row in roster.items():
        identity = dict(model=row["model_name"], brand=row["brand_name"], own=row["own"], in_pool=row["in_pool"])
        require(identity == approved[key] and row["status"] == "matched"
                and data["scope"][key]["own"] is row["own"], "补充查询身份与批准名单不符")
        members[key] = dict(identity, evidence=row["evidence_id"], weekly=[])
    nodes, _, _ = observations(cfg, raw, roster)
    for node in nodes:
        d, ref = node["data"], node["evidence"]
        sku = d["model_code"]
        members[sku]["weekly"].append(dict(sku=sku, channel=d["channel"], week=d["period_label"],
            quantity=d["quantity_units"], amount=d["amount_cny"], source=ref["table"], evidence_id=node["id"],
            row_ids=ref.get("raw_row_ids", []), content_sha256_counts=ref.get("content_sha256_counts", {})))
    return members, nodes


def apply_selections(reviewer, board, decisions, allowed):
    """A decision is a maximum rank for one verified opponent. Revalidate each edition."""
    main = board["main"]
    results = {}
    for sku, decision in decisions.items():
        peer, rank = decision["peer"], decision["rank"]
        require(type(rank) is int and 1 <= rank <= 3 and decision["reason"]
                and decision["action"] in ("换竞品", "调序", "保留"), "竞品批准内容不完整")
        for key, field in ((sku, "subject"), (peer, "target")):
            require(key in allowed and key in reviewer.nodes, "已批准对手需要重新核对授权与画像")
            node = reviewer.nodes[key]
            require([node["brand"], node["model"], reviewer.products[key].own] == decision[field],
                    "竞品复核身份已变化")
        require(not reviewer.excluded(sku, peer), "已批准对手身份冲突")
        _, _, forms, _, price, scale, _ = reviewer.compare(sku, peer)
        rows = main[sku]
        before = [r["sku"] for r in rows[:3]]
        require(not forms and price and price < 2 and scale and scale <= 1.3,
                "已批准对手的形态、用途、价格或规格需要重审")
        if peer not in before[:rank]:
            target = next((r for r in rows if r["sku"] == peer), None)
            if target is None:
                target = dict(reviewer.extra(sku, peer, None), selection="反向验证")
            else:
                rows.remove(target)
            if decision["action"] == "换竞品":
                previous = next((r for r in rows[:3] if r["sku"] == decision["displaced"]), None)
                if previous:
                    rows.remove(previous)
                    rows.insert(2, previous)
            rows.insert(rank - 1, target)
            require(len(rows) <= 10, "保留经营依据后超过可展示顺位")
            for i, row in enumerate(rows, 1):
                row["rank"] = i
        results[sku] = dict(before=before, after=[r["sku"] for r in rows[:3]], decision=decision)
    if results:
        inverse = {k: [] for k in main}
        for sku, rows in sorted(main.items()):
            for row in rows:
                inverse[row["sku"]].append(sku)
        board["tracked_by"] = inverse
    return results
