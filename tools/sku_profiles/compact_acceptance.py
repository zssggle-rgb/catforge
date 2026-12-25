"""Audit sealed receipts offline, then traverse claims from the opposite end of the graph."""
from analysis import digest, packed, require
from compact_calls import Ledger, VERSION
from compact_chain import build_compact
from evidence_check import inspect_candidate
from product_material import ProductMaterial, fingerprint


def source_discrepancies(facts, passages, pairs):
    """Keep both observations for later correction by the data owner."""
    def observation(key):
        slot, value = passages[key] if key in passages else (key, facts["parameters"][key]["raw"])
        origin = facts["origins"][slot]
        return dict(ref=key, value=value, table=origin["table"], row=origin["raw_row_id"],
                    field=origin.get("field", slot), period=origin.get("period"), time=origin.get("time"))

    return [dict(sku=facts["identity"]["sku"], left=observation(a), right=observation(b), status="待核")
            for a, b in pairs]


def inspect_additions(audit, rows, points, dirs, bodies):
    for pair, option in audit["options"].items():
        r, s = pair.split("/")
        if r not in dirs or s not in points:
            continue
        p = points[s]
        refs = set(dirs[r]["refs"]) & bodies
        extra = refs.intersection(p["technology"] + p["function"] + p["performance"]) - set(p["basis"])
        expected = extra | refs.intersection(p["basis"])
        require(extra and set(option["anchors"]) == expected, "补证未落到同款对应字段")
        vote = audit["votes"].get(pair)
        edge = rows[r]["edges"].get(s, {})
        if vote == "OK" and option["agreed"]:
            require(edge.get("origin") == "定向复验" and expected <= set(edge["anchors"]), "已核补证丢失")
        elif vote in ("OK", "DETAIL"):
            require(set(rows[r]["supplemental"].get(s, [])) == expected, "辅助证据丢失")
    for r, row in rows.items():
        for s, refs in row["supplemental"].items():
            key = r + "/" + s
            require(s in points and audit["votes"].get(key) in ("OK", "DETAIL")
                    and refs == audit["options"][key]["anchors"], "辅助证据未经独立审核")


def inspect(raw, bundle):
    g = bundle["groups"]
    facts = g["facts"]["value"]
    src = ProductMaterial(facts, raw.fields, digest((packed(facts) + "\n").encode()))
    require(inspect_candidate(raw, facts)["status"] == "verified" and
            raw.identity == bundle["identity"] == facts["identity"] and
            src.checksum == bundle["evidence_sha256"] == g["facts"]["sha256"], "同款凭据不一致")
    omitted = set(bundle["audit"]["omitted"])
    passages = {k: v for k, v in src.passages().items() if v[0] not in omitted}
    bodies = {k for k, (slot, _) in passages.items() if facts["source_slots"][slot]["kind"] == "selling_point"
              and facts["origins"][slot]["anchors"][int(k.split(".")[-1]) - 1][0] == "description"}
    points = g["product"]["value"]["points"]
    dirs = g["demand"]["value"]["directions"]
    links = g["links"]["value"]
    audit = bundle["audit"]
    final = g["reasons"]["value"]
    primary = g["reasons"]["view"]["primary"]
    review = audit["review"]
    for sid in review.get("withheld_reverse", []):
        require(not review["reverse"][sid] and "reverse/" + sid in bundle["unresolved"]
                and not links["reverse"].get(sid) and bundle["state"] == "partial",
                "无效反向提名未隔离")
    for r in review["omitted_checks"]:
        require(r in bundle["pending"] and r not in dirs and r not in final["drivers"]
                and r not in links["rows"], "未表态的需求被当作已审核")
    view = g["reasons"]["view"]
    expected = {h: line for h, line in final["whole"].items() if line["role"] == "核心"}
    extras = {h: line["role"] for h, line in final["whole"].items() if h in review["main"] and h not in expected}
    conflicts = {h: ["核心", False] for h in expected if h not in review["main"]}
    n = len(audit["forward"]["motives"])
    require(view["priority_undetermined"] == (n > 1 and len(review["main"]) in (0, n)), "遗漏未区分主次的复核")
    require(primary == expected and extras == view["additional"] and conflicts == view["disagreements"],
            "主线、补充提名与主次分歧混淆")
    for key, status in audit.get("boundary", {}).items():
        if status != "OK":
            require(key in bundle["pending"] and key not in points and key not in dirs and key not in final["whole"]
                    and all(key not in h["points"] for h in final["whole"].values()),
                    "越界结论未隔离")
    inspect_additions(audit, links["rows"], points, dirs, bodies)
    require(primary and final["drivers"] and not bundle["pending"].keys() & (points.keys() | dirs.keys() |
            final["whole"].keys()), "待核项流入使用范围或缺主线")
    for sid, p in points.items():
        require(p["basis"] and all(set(p[field]) <= passages.keys() for field in
                ("basis", "lead", "function", "technology", "performance"))
                and not omitted.intersection(p["parameters"]), "利益失去原文")
        require(review["checks"][sid] == "OK" and sid in audit["profiles"]["points"]
                and all(v == p[k] for k, v in audit["profiles"]["points"][sid].items()), "利益未经审核或被改写")
    direct = set()
    reverse = {k: {} for k in points}
    require(links["rows"].keys() == dirs.keys(), "需求方向遗漏")
    for r, row in links["rows"].items():
        q = dirs[r]
        require(q["refs"] and set(q["refs"]) <= passages.keys() and row["standard"] == q["compare"],
                "选择标准与原文不一致")
        for s, edge in row["edges"].items():
            require(s in points and r + "/" + s not in links["held"], "未确认关联")
            reverse[s][r] = edge["role"]
            checked = set(edge["anchors"])
            basis = set(points[s]["basis"])
            refs = set(q["refs"])
            prefix = {"直接回应": "", "比较前提": "?", "补充依据": "+"}[edge["role"]]
            require(prefix + s in audit["forward"]["links"][r] and prefix + r in review["reverse"][s],
                    "缺少双向提名")
            if edge["origin"] == "定向复验":
                pair = r + "/" + s
                require(not prefix and audit["votes"].get(pair) == "OK" and audit["options"][pair]["agreed"]
                        and audit["boundary"][r] == "OK", "未获独立准许")
                basis.update(audit["options"][pair]["anchors"])
            if edge["role"] == "直接回应":
                require(checked and checked <= refs | basis and checked & refs and checked & basis,
                        "直接回应缺少可核对引文")
                direct.add(r)
    require(reverse == links["reverse"], "反向关系不完整")
    require(direct and 2 * len(direct) >= len(dirs), "多数方向缺少直接依据，须复核")
    for h, row in final["whole"].items():
        require(row["points"] and set(row["points"]) <= points.keys() and
                set(row["sources"]) == {k for s in row["points"] for k in points[s]["basis"]},
                "整机结论越界")
        vote = audit.get("scope", {}).get("checks", {}).get(h)
        if vote == "EXTEND":
            witness = audit["scope"]["input"][h]
            original = audit["forward"]["motives"][h]
            endorsed = set(review["support"][h]) & points.keys()
            common = endorsed.intersection(original["points"])
            quotes = {k: passages[k][1] for s in common for k in points[s]["basis"]}
            extra = {s: {k: passages[k][1] for k in points[s]["basis"]} for s in endorsed - common
                     if bodies.intersection(points[s]["basis"]) - quotes.keys()}
            require(common and extra and review["checks"][h] == "OK" and
                    row["text"] == original["text"] == witness["text"] and set(witness["points"]) == common
                    and witness["quotes"] == quotes and extra == witness["supplement"]
                    and set(row["points"]) == common | extra.keys(), "互补支撑未经独立核验")
        elif vote == "OK":
            witness = audit["scope"]["input"][h]
            require(set(row["points"]) <= set(review["support"][h]) and witness["points"] == row["points"]
                    and set(row["points"]) <= set(audit["forward"]["motives"][h]["points"])
                    and row["text"] == witness["text"] == audit["forward"]["motives"][h]["text"]
                    and witness["quotes"] == {k: passages[k][1] for k in row["sources"]}, "定向回查扩大依据")
        else:
            require(review["checks"][h] == "OK" and set(row["points"]) == set(review["support"][h])
                    and set(row["points"]) <= set(audit["forward"]["motives"][h]["points"])
                    and row["text"] == audit["forward"]["motives"][h]["text"],
                    "未经审核的整机结论")
    for r, item in final["drivers"].items():
        require(r in direct and r not in links["aliases"] and item["criterion"] == dirs[r]["compare"]
                and item["points"] and item["reasons"] and all(reverse[s][r] == "直接回应" for s in item["points"])
                and set(item["anchors"]) == {p for s in item["points"] for p in links["rows"][r]["edges"][s]["anchors"]}
                and all(r in final["whole"][h]["standards"] for h in item["reasons"]), "候选因素失去直接依据")
    require(fingerprint(g) == bundle["result_sha256"], "候选组摘要不符")
    return dict(source_conflicts=source_discrepancies(facts, passages, audit["conflicts"]),
                points=len(points), directions=len(dirs), direct=len(direct - links["aliases"].keys()),
                held=len(links["held"]), primary=[p["text"] for p in primary.values()],
                drivers=len(final["drivers"]), pending=len(bundle["pending"]), unresolved=len(bundle["unresolved"]),
                complete=bundle["state"] == "complete")


def audit_one(batch, sku, raw, rec, bundle):
    policy = batch.cfg["pipeline"]
    book = Ledger(batch.out / sku, batch.cfg["engine"], raw.identity, policy, batch.gate, replay=True)
    candidate = build_compact(raw, book, batch.rows[sku]["evidence_sha256"], policy)
    stats = book.summary()
    if policy.get("scope_check"):
        evidence = bundle["audit"]
        require(evidence["boundary"].keys() == (evidence["profiles"]["directions"].keys() |
                evidence["profiles"]["points"].keys() | evidence["forward"]["motives"].keys()), "原文范围复核缺项")
    require(rec["pipeline"] == bundle["pipeline"] == VERSION and stats == rec["metrics"]
            and rec["calls"] == stats["issued"] + stats["reused"] and book.steps == rec["steps"]
            and packed(candidate) == packed(bundle), "预算或离线回放不一致")
    return dict(**inspect(raw, bundle), metrics=stats)
