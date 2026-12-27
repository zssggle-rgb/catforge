"""Build and check the CR-05 product ranking for each approved category edition."""
from collections import defaultdict
import grp
import json
from pathlib import Path

from tools.fact_graph.review import ident, literal
from tools.metric_graph.sources import configuration, require, roster_filter
from . import release
from .engine import digest
from .sources import pg


def roster(site, code, granted, *, reassigned=()):
    """Include market-only rows. Pending approved admissions can precede the pool transaction."""
    cfg = configuration(code)
    pool, dim = (ident(cfg.tables[k]) for k in ("scope", "attributes"))
    extra = ", ".join(f"({literal(k)}, {'TRUE' if v['own'] else 'FALSE'})"
                     for k, v in sorted(granted.items()))
    sql = f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
    WITH pending(model_code, own) AS (VALUES {extra}),
    roster AS (SELECT model_code, own FROM {pool} WHERE {roster_filter(cfg)}
               UNION SELECT model_code, own FROM pending)
    SELECT json_build_array(s.model_code, s.own, row_to_json(d))
    FROM roster s LEFT JOIN {dim} d USING(model_code)
    ORDER BY s.model_code;
    ROLLBACK;"""
    values = [json.loads(x) for x in pg(site, sql).splitlines()]
    # UNION retains both rows for a pending promotion. Check the exact pair and
    # identical dimension evidence before accepting the signed new role.
    moved = set(reassigned)
    if moved:
        for sku in moved:
            pair = [(flag, attrs) for key, flag, attrs in values if key == sku]
            require(sku in granted and granted[sku]["own"] is True and granted[sku]["in_pool"] is True
                    and len(pair) == 2 and {flag for flag, _ in pair} == {False, True}
                    and pair[0][1] == pair[1][1], "更正机型的原身份或配置不一致")
        values = [row for row in values if row[0] not in moved or row[1] is True]
    attrs = {k: d for k, _, d in values}
    roles = {k: dict(own=own) for k, own, _ in values}
    require(len(attrs) == len(values) and all(attrs.values()) and granted.keys() <= attrs.keys()
            and all(roles[k]["own"] is row["own"] for k, row in granted.items())
            and all(type(r["own"]) is bool for r in roles.values()), "机型池与参数身份不符")
    return attrs, roles


def prices(rows, weeks):
    result = defaultdict(dict)
    totals = defaultdict(lambda: [0, 0])
    for item in rows:
        row = item["data"]
        week = row["period_label"]
        if week not in weeks:
            continue
        q, amount = (float(row[k] or 0) for k in ("quantity_units", "amount_cny"))
        if q > 0 and amount > 0:
            k = row["model_code"]
            cells = result[k].setdefault("cells", {})
            key = (week, row["channel"])
            require(key not in cells, "重复的周渠道成交")
            cells[key] = amount / q
            totals[k][0] += amount
            totals[k][1] += q
    for k, (amount, q) in totals.items():
        result[k]["mean"] = amount / q
    return dict(result)


def inputs(site, plan, entry, anchor, *, reassigned=()):
    from field_order import evidence_inputs
    from intake import read as checked
    from peer_board import Inputs
    from recompute_evidence import Frozen
    from weekly_inputs import pinned

    code = entry["category_code"]
    pack = entry["pack"]
    manifest = pinned(pack)
    require(manifest["edition"] == entry["edition"] and manifest["category_code"] == code, "图包版本不一致")
    folder = Path(pack["path"]).parent
    def layer(key):
        name = key + ".json"
        return checked(folder / name, manifest["files"][name])

    graph = layer("peers")
    purposes = layer("purposes")
    markets = layer("markets")
    ref = anchor["graph"]
    frozen = Frozen(Path(ref["path"]), ref["sha256"])
    require(frozen.scope == graph["scope"] == markets["scope"] == purposes["scope"], "配置来源不一致")
    market = frozen.plan("chain")["config"]["market"]
    docs = evidence_inputs(frozen.originals(), layer("comparison"), market)["docs"]
    texts = {k: {ref: t[1] for ref, t in doc["passages"].items() if t[1]} for k, doc in docs.items()}
    src = plan["categories"][code]["release"]
    release_info = pinned(src)
    facts = checked(Path(src["path"]).with_name("metric-weekly.json"), release_info["metric_weekly_sha256"])
    grant = release_info["grant"]
    allowed = set(grant["own"] + grant["competitors"])
    registered = {r["model_code"]: r for r in facts["roster"] if r["model_code"] in allowed}
    require(registered.keys() == allowed and graph["nodes"].keys() <= allowed, "确认授权名单不一致")
    attrs, roles = roster(site, code, registered, reassigned=reassigned)
    current = prices(facts["nodes"], graph["tracking"]["weeks"][-4:])
    for k, row in graph["nodes"].items():
        p = current.get(k, {}).get("mean")
        require(not row["price"] or (p and abs(p - float(row["price"])) <= .01), "周成交与竞品图价格不一致")
    return Inputs(graph=graph, purposes=purposes, markets=markets, passages=texts,
                  capacity=market["capacity_field"], prices=current, attributes=attrs, scope=roles), allowed


def prepare(site, plan, entry, anchor, run, *, reassigned=()):
    """Publish a restricted projection and retain the full product graph inside the factory."""
    from peer_board import Review, verify
    from peer_budget import apply_budget
    from weekly_inputs import pinned
    from .board_decisions import apply_selections, query_members
    from run import fingerprint

    data, allowed = inputs(site, plan, entry, anchor, reassigned=reassigned)
    source = data["graph"]
    code = entry["category_code"]
    pin = anchor.get("board_review")
    decisions = pinned(pin) if pin else {}
    members = {}
    if pin:
        require(decisions.get("schema") == "board-decisions-v1" and decisions.get("review_status") == "approved"
                and decisions["reference"] and all(decisions[key] == source["scope"][key]
                for key in ("category_code", "project_id")), "竞品审核依据或范围不符")
        src = plan["categories"][code]["release"]
        members, nodes = query_members(site, code, decisions["monitor"], allowed, data, src, run)
        data["prices"].update(prices(nodes, source["tracking"]["weeks"][-4:]))
        # Signed market-only members can be both subjects and candidates.
        # Do not extend the grant to unapproved factory-only products.
        allowed = allowed.union(members)
    reviewer = Review(data)
    board, first = reviewer.publish(allowed)
    reviewed = apply_selections(reviewer, board, decisions.get("selections", {}), allowed)
    budget = apply_budget(reviewer, board, allowed, decisions.get("selections", {}))
    comparison = anchor.get("comparison_review")
    if comparison:
        from peer_market import review_market
        from .comparison_source import market

        rule = pinned(comparison)
        require(rule.get("schema") == "comparison-v1" and rule.get("review_status") == "approved"
                and rule["reference"] and all(rule[key] == source["scope"][key]
                for key in ("category_code", "project_id")), "市场竞品审核依据或范围不符")
        reviewer, evidence, audit = review_market(data, board, allowed, decisions.get("selections", {}),
                                                 market(site, data), rule["facts"])
        allowed = allowed.union(evidence)
    verify(board, source, allowed)
    after = reviewer.audit(board["main"])
    directory = run / "product-boards" / code
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    record = dict(schema="product-board-v1", scope=source["scope"], edition=entry["edition"],
                  pack=entry["pack"]["sha256"], program=(Path(__file__).resolve().parents[2] /
                  "SOURCE_COMMIT").read_text().strip(), attributes=fingerprint(data["attributes"]),
                  roles=fingerprint(data["scope"]), tracking=board)
    if pin:
        record.update(approval=pin["sha256"], query_members=members)
    if comparison:
        proof = dict(scope=source["scope"], members=evidence, review=audit, rule=rule)
        release.atomic(directory / "comparison-evidence.json", proof)
        record.update(comparison_approval=comparison["sha256"], comparison_evidence=fingerprint(proof),
                      comparison_members={k: v["identity"] for k, v in evidence.items()})
        record["comparison_digest"] = fingerprint([record["scope"], record["comparison_approval"],
                                                   record["comparison_evidence"], record["comparison_members"]])
    release.atomic(directory / "board.json", record)
    release.atomic(directory / "verification.json",
                   dict(before=first, after=after, reviewed=reviewed, budget=budget))
    keys = sorted(allowed)
    scoped = dict(weeks=board["weeks"], main={k: board["main"][k] for k in keys},
                  tracked_by={k: [j for j in board["tracked_by"][k] if j in allowed] for k in keys})
    verify(scoped, source, allowed)
    approved = dict(record, tracking=scoped, factory=digest(directory / "board.json"),
                    run=str(run.relative_to(site["state"])))
    release.atomic(directory / "projection.json", approved)
    target = Path(site["app"]) / "acceptance" / f"product-{run.name}-{code}.json"
    require(not target.exists() and not target.is_symlink(), "竞品发布文件重名")
    release.atomic(target, approved, grp.getgrnam("catforge-gtm-mcp").gr_gid)
    target.chmod(0o440)
    require(digest(target) == digest(directory / "projection.json"), "发布投影不一致")
    return dict(path=str(target), sha256=digest(target))


def validate(entry, state=None):
    from peer_board import verify
    from run import fingerprint
    from weekly_inputs import pinned
    from intake import read as checked

    ref = entry["board"]
    current = pinned(ref)
    source = pinned(entry["pack"])
    graph = checked(Path(entry["pack"]["path"]).with_name("peers.json"), source["files"]["peers.json"])
    require(current["scope"] == graph["scope"] and current["edition"] == entry["edition"]
            and current["pack"] == entry["pack"]["sha256"], "正式竞品版本不一致")
    tracking = current["tracking"]
    if "comparison_members" in current:
        require(current["comparison_members"].keys() <= tracking["main"].keys()
                and current["comparison_digest"] == fingerprint([current["scope"], current["comparison_approval"],
                    current["comparison_evidence"], current["comparison_members"]]), "市场竞品身份不符")
    verify(tracking, graph, set(tracking["main"]))
    total = len(tracking["main"])
    if state is not None:
        name = current["run"]
        require(name and not Path(name).is_absolute() and ".." not in Path(name).parts,
                "竞品来源批次错误")
        folder = Path(state) / name / "product-boards" / entry["category_code"]
        require(folder.resolve() == folder and folder.is_relative_to(state), "竞品来源目录错误")
        full = checked(folder / "board.json", current["factory"])
        if "comparison_members" in full:
            proof = json.loads((folder / "comparison-evidence.json").read_bytes())
            require(full["comparison_digest"] == current.get("comparison_digest")
                    and fingerprint(proof) == full["comparison_evidence"] == current["comparison_evidence"]
                    and proof["scope"] == current["scope"]
                    and {k: v["identity"] for k, v in proof["members"].items()}
                    == full["comparison_members"] == current["comparison_members"], "市场竞品证据不符")
        require(full["pack"] == entry["pack"]["sha256"] and full["scope"] == current["scope"]
                and full.get("approval") == current.get("approval")
                and full.get("query_members") == current.get("query_members")
                and all(full["tracking"]["main"][k] == rows for k, rows in tracking["main"].items()),
                "正式投影与机型池竞品不符")
        verify(full["tracking"], graph, set(tracking["main"]))
        total = len(full["tracking"]["main"])
    return dict(sha256=ref["sha256"], factory=current["factory"], count=len(tracking["main"]), total=total)


def daily_check(ref, categories, state):
    from weekly_inputs import pinned
    entries = pinned(ref)["entries"]
    require({e["category_code"] for e in entries if e.get("board")} == set(categories),
            "竞品榜缺失品类")
    results = {}
    for entry in entries:
        code = entry["category_code"]
        results[code] = validate(entry, state)
        anchor = categories[code].get("board_review")
        if anchor:
            pinned(anchor)
            require(pinned(entry["board"]).get("approval") == anchor["sha256"], "竞品审核批准版本已变化")
        comparison = categories[code].get("comparison_review")
        if comparison:
            pinned(comparison)
            require(pinned(entry["board"]).get("comparison_approval") == comparison["sha256"],
                    "市场竞品批准版本已变化")
    return dict(registry=ref, categories=results)
