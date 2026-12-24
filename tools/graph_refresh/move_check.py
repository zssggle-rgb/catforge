"""Independent replay of a proposed market move from pinned inputs, never from builder totals."""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import _key, require

from .move_source import Snapshot


def _paths(p, move, rules, field):
    """Reverse lookup by exact quotation. A shared slot by itself is insufficient."""
    result, hits = [], set()
    for row in [*move.get("positioning", []), *move["profile"]["claims"]]:
        slot = row["slot"]
        texts = [row.get(k) or "" for k in ("title", "description")]
        line = " ".join(texts)
        items = {k: v["detail"] for k, v in p["items"].items()
                 if any(e["ref"] == f"E{slot}" and e.get("excerpt") and any(e["excerpt"] in t for t in texts)
                        for e in v["detail"]["evidence"])}
        for need in field["needs"]:
            rule = rules["needs"][need]
            if not rule.get("point") or not re.search(rule["point"], line, re.I):
                continue
            hits.add(slot)
            if rule.get("exclude_point") and re.search(rule["exclude_point"], line, re.I):
                continue
            valid = defaultdict(list)
            for key, item in items.items():
                desc = item["name"] + " " + item["statement"]
                if key.startswith("C"):
                    origin = p["items"][key]
                    if origin.get("origin_market") == move["market"] and field["code"] not in origin.get("approved", []):
                        continue
                    allowed = set(rule.get("codes", []))
                    if not allowed.intersection(p["items"][key].get("codes", [])):
                        continue
                    if not re.search(rule["criterion"], desc, re.I):
                        continue
                elif key.startswith("T") and rule.get("question") and not re.search(rule["question"], desc, re.I):
                    continue
                elif key.startswith("S") and (not re.search(rule["point"], item["name"], re.I)
                        or (rule.get("exclude_point") and re.search(rule["exclude_point"], item["name"], re.I))):
                    continue
                valid[key[0]].append(key)
            for t in valid["T"]:
                for c in valid["C"]:
                    context = " ".join(items[k][col] for k in (t, c) for col in ("name", "statement"))
                    if not re.search(field.get("context", ""), context, re.I):
                        continue
                    for s in valid["S"]:
                        ids = [t, c, s]
                        bindings = {p["items"][k].get("binding") for k in ids}
                        if len(bindings) != 1 or not all(bindings):
                            continue
                        conflicts = [v["query"]["field"] for v in move["conflicts"] if slot in v["query"]["slots"]]
                        result.append(dict(slot=slot, items=ids, need=need, task=items[t]["name"],
                                           adopted=sorted(set(rule["codes"]) & set(p["items"][c]["codes"])),
                                           binding=p["items"][c]["binding"],
                                           criterion=items[c]["name"], point=items[s]["name"], quote=line,
                                           optional=bool(rules.get("conditional_point") and
                                                         re.search(rules["conditional_point"], line, re.I)),
                                           conflicts=conflicts, source=[move["profile"]["period"],
                                                                      move["profile"]["row_id"], slot],
                                           evidence_id=hash_of([row] + [p["items"][i] for i in ids])))
    return sorted(result, key=lambda r: (field["needs"].index(r["need"]), r["slot"], r["items"])), sorted(hits)


def _fields(p, move, cfg):
    fields, members = {}, []
    for f in next((r["fields"] for r in cfg["base_markets"] if r["name"] == move["market"]), []):
        key = move["market"] + " · " + f["name"]
        paths, hits = _paths(p, move, cfg, f)
        count = 1 if f.get("needs_match") == "any" else len(set(f["needs"]))
        status = "review" if hits else "unknown"
        if paths and len({r["need"] for r in paths}) >= count:
            status = "conditional"
            if len({r["need"] for r in paths if not r["optional"]}) >= count:
                status = "supported"
                members.append(key)
        fields[key] = dict(status=status, code=f["code"], question=f["outcome"], paths=paths, screened=hits)
    return fields, sorted(members)


def _replacement(data, sku, result):
    p, move, cfg = data["products"][sku], data["moves"][sku], data["rules"]
    attrs = move["profile"]["attributes"]
    def text(v):
        return str(v).strip() if v is not None else ""
    targets = {o["market"] for o in data["overrides"] if o.get("sku", sku) == sku and o["when"]
               and all(k in attrs and text(attrs[k]) == text(v) for k, v in o["when"].items())}
    if not targets:
        spec = [text(attrs.get(key)) for key in cfg["spec_fields"]]
        require(all(v.casefold() not in {"", "-", "未知", "null"} for v in spec), "Unknown specification")
        targets = {x["name"] for x in cfg["base_markets"] for row in x["specs"] if spec == list(map(text, row))}
    require(targets == {move["market"]} and p["market"] not in targets and
            move["profile"]["sku"] == sku and move["profile"]["claims"] == p["profile"]["claims"],
            "Misclassified market or changed evidence")
    fields, members = _fields(p, move, cfg)
    require(result == dict(previous=p["market"], market=move["market"], members=members, fields=fields,
                           old_fields=sorted(p["fields"]), profile=move["profile"], conflicts=move["conflicts"],
                           evidence_id=move["impact"]["evidence_id"], field_review=move["impact"]["field_review"],
                           role="pending"), "Scope, battlefield evidence or role mismatch")


def _ledger(data, result, markets, channel, sales, after):
    """Reconstruct membership independently, then price and sum each claimed list."""
    basis = data["basis"]
    groups = defaultdict(set)
    affected = {v[k] for v in result["replacements"].values() for k in ("previous", "market")}
    for m in affected:
        groups[m, "market", m] = set()
    for s, p in data["products"].items():
        m = markets[s]
        if m not in affected:
            continue
        groups[m, "market", m].add(s)
        change = result["replacements"].get(s) if after else None
        for name in change["members"] if change else p["fields"]:
            groups[m, "field", name].add(s)
        if s in sales:
            v = sales[s]["average_price_cny"]
            label = "成交价未知"
            if v and Decimal(v) > 0:
                label = basis["labels"][m][sum(Decimal(v) >= Decimal(str(x)) for x in basis["cuts"][m])]
            groups[m, "band", m + "｜" + label].add(s)
    for (market, kind, name), ids in groups.items():
        observed = sorted(ids & sales.keys())
        units = sum(Decimal(sales[s]["quantity_units"]) for s in observed)
        amount = sum(Decimal(sales[s]["amount_cny"]) for s in observed)
        yield dict(market=market, kind=kind, name=name, channel=channel, skus=sorted(ids), observed=observed,
                   units=str(units) if observed else None, amount=str(amount) if observed else None)


def _eligible(data, markets, channel, sales, old, result):
    products, cfg, changes = data["products"], data["rules"], result["replacements"]
    prices = {s: float(r["average_price_cny"]) for s, r in sales.items()
              if r["average_price_cny"] and Decimal(r["average_price_cny"]) > 0}
    groups = [set(map(_key, g)) for g in data["groups"]]
    affected = {r["anchor"] for r in old if r["channel"] in (channel, None)} | changes.keys()
    for a, pa in prices.items():
        market = markets[a]
        if market not in data["basis"]["cuts"]:
            continue
        cuts = data["basis"]["cuts"][market]
        pool = []
        for b, pb in prices.items():
            if markets[b] != market or products[b]["own"] is not False or products[b]["in_pool"] is not True:
                continue
            brands = {_key(products[s]["brand"]) for s in (a, b)}
            if len(brands) < 2 or not all(brands) or any(brands <= g for g in groups):
                continue
            distance = abs(bisect_right(cuts, pa) - bisect_right(cuts, pb))
            if distance > 1 or abs(pa-pb) / min(pa, pb) > cfg["boundary_gap" if distance else "price_gap"] + 1e-10:
                continue
            attrs = [data["moves"].get(s, products[s])["profile"]["attributes"] for s in (a, b)]
            if any(r.get(k) in cfg["broad_values"] for k in cfg["spec_fields"] for r in attrs):
                caps = [float(r[cfg["capacity_field"]]) for r in attrs
                        if r.get(cfg["capacity_field"]) not in ("", None, "-")]
                if len(caps) != 2 or min(caps) <= 0 or max(caps)/min(caps) > 1 + cfg["capacity_gap"] + 1e-10:
                    continue
            evidence = defaultdict(list)
            for s in (a, b):
                for name, item in changes.get(s, products[s])["fields"].items():
                    if s not in changes or item["status"] == "supported":
                        refs = [p["evidence_id"] for p in item["paths"] if not p.get("optional")]
                        if refs:
                            evidence[name].append(refs)
            shared = {k: v for k, v in evidence.items() if len(v) == 2}
            cited = set(shared)
            for s in (a, b):
                if s in changes:
                    continue
                for key in shared:
                    if not any(p["citations"] for p in products[s]["fields"][key]["paths"]):
                        cited.discard(key)
            pool.append(dict(peer=b, price=pb, shared=shared, match="相邻带" if distance else "同带",
                             current_quotes=sorted(cited), basis="common_questions" if shared else "price_only"))
        if a in affected or any(r["peer"] in changes for r in pool):
            pool.sort(key=lambda r: (-len(r["shared"]), abs(pa-r["price"]), r["peer"]))
            yield dict(anchor=a, market=market, channel=channel, price=pa, ranked=pool)


def verify(data: Snapshot, result):
    require(set(result) == {"schema", "source", "input", "review_status", "confidence", "replacements", "before",
                            "after", "withdraw", "recheck", "comparisons", "profile_checks"}
            and result["schema"] == "market-move/v1"
            and result["source"] == data["source"] and result["input"] == hash_of(data)
            and result["review_status"] == "pending" and result["confidence"] == "qualitative_only"
            and result["replacements"].keys() == data["moves"].keys(), "Unbound or expanded overlay")
    for sku in data["moves"]:
        _replacement(data, sku, result["replacements"][sku])
    base = {s: p["market"] for s, p in data["products"].items()}
    target = base | {s: p["market"] for s, p in data["moves"].items()}
    old = [e for e in data["relations"] if data["moves"].keys() & {e["anchor"], e["peer"]}]
    for label in ("withdraw", "recheck"):
        expected = [e for e in old if (base[e["anchor"]] == base[e["peer"]] and
                    target[e["anchor"]] != target[e["peer"]] and
                    e["route"] in {"同市场选购", "同预算选购"}) == (label == "withdraw")]
        require(sorted(map(hash_of, expected)) == sorted(map(hash_of, result[label])), "Incorrect old edge scope")
    sales = defaultdict(dict)
    for r in data["sales"]:
        s, c = r["model_code"], r["channel"]
        require(c in data["basis"]["channels"] and r["period_label"] == data["source"]["period"]
                and s in base and s not in sales[c], "Foreign or duplicate weekly observation")
        qty, amount = Decimal(r["quantity_units"]), Decimal(r["amount_cny"])
        if qty > 0 and amount > 0:
            require(r["average_price_cny"] is not None and Decimal(r["average_price_cny"]) == amount / qty,
                    "Price does not reconcile with sales")
        else:
            require(not r["average_price_cny"] or Decimal(r["average_price_cny"]) <= 0, "Invalid positive price")
        sales[c][s] = r
    for stage, markets in (("before", base), ("after", target)):
        ledger = [v for c in data["basis"]["channels"]
                  for v in _ledger(data, result, markets, c, sales[c], stage == "after")]
        require(sorted(map(hash_of, ledger)) == sorted(map(hash_of, result[stage])), "Wrong volume, value or roster")
    peers = [v for c in data["basis"]["channels"] for v in _eligible(data, target, c, sales[c], old, result)]
    checks = {}
    for group in peers:
        for row in group["ranked"]:
            pair = [group["anchor"], row["peer"]]
            for s in pair:
                p = data["products"][s]
                if s not in checks and s not in data["moves"] and not p["fields"] and p["items"]:
                    fields, names = _fields(p, dict(p, conflicts=[]), data["rules"])
                    checks[s] = {k: fields[k] for k in names}
            if set(pair) & checks.keys():
                sets = []
                for s in pair:
                    if s in result["replacements"]:
                        sets.append(set(result["replacements"][s]["members"]))
                    else:
                        sets.append({k for k, v in checks.get(s, data["products"][s]["fields"]).items()
                                     if v["paths"]})
                if sets[0] & sets[1]:
                    row.update(basis="profile_review", leads=sorted(sets[0] & sets[1]))
    require(checks == result["profile_checks"], "Unsupported peer inference")
    require(sorted(map(hash_of, peers)) == sorted(map(hash_of, result["comparisons"])),
            "Changed ranking, evidence or missing direction")
    return dict(input=hash_of(data), output=hash_of(result), moves=len(data["moves"]),
                affected_lists=len(peers), old_edges=len(old), status="verified_pending_review")
