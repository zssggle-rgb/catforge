"""Read-only end-to-end checks and isolated stage-level change/rollback trials."""

from bisect import bisect_right
from collections import Counter
from decimal import Decimal, InvalidOperation

from intake_check import require
from market_policy import limits
from run import fingerprint

_TABLES = dict(values="drivers", markets="members", fields="fields", peers="peers", roles="roles")
_STAGES = tuple(_TABLES)
_DEPENDENCIES = {
    "weekly": ("markets", "fields", "peers", "roles"),
    "withdraw": ("values", "fields", "peers", "roles"),
}


def verify_relations(result, data):
    """Verify the same market, field, main-list and reverse-edge contracts as a full run."""
    import field_verify
    import peer_verify
    import segment_verify
    markets, fields = result["markets"], result["purposes"]
    require(set(result) == {"markets", "purposes", "peers"}
            and set(data["skus"]) == fields["products"].keys() == data["values"]["sources"].keys()
            == data["comparison"]["products"].keys()
            and all(v["source_sha256"] == data["values"]["sources"][k] for k, v in fields["products"].items()),
            "画像版本或范围不符")
    market_counts = segment_verify.verify(markets, data)
    current = dict(data, markets=markets)
    field_counts = field_verify.verify(fields, current)
    current.update(purposes=fields, pin=fingerprint([markets, fields]))
    peer_counts = peer_verify.verify(result["peers"], current)
    return dict(markets=market_counts, purposes=field_counts, peers=peer_counts)


def _rebuild(data, stages):
    # The dispatcher also imports this checker. Never enter the model path here.
    from chain_stages import rebuild
    built = rebuild(dict(data), stages)
    require(set(built) == set(stages), "实际重算范围与依赖不符")
    return built


def _trace(data):
    """Validate joins against source documents, independently of rebuild logic."""
    skus = set(data["skus"])
    questions = data["needs"]["questions"]
    evidence = data["values"]["questions"]
    drivers, members, fields, peers, roles = (data[k][table] for k, table in _TABLES.items())
    require(all(data[stage]["scope"] == data["scope"] for stage in _STAGES), "混入其他范围或版本的图")
    require(skus <= data["roster"].keys() and members.keys() == data["roster"].keys(),
            "名单与量价机型范围不一致")
    require(roles.keys() == fields.keys() and peers.keys() <= skus, "角色或竞品范围错位")
    counts = Counter(support_edges=0, field_edges=0, peer_edges=0)
    support = {}
    withdrawn = set(data.get("withdraw", ()))
    for driver, value in drivers.items():
        keys = value["members"]
        support[driver] = set(keys)
        require(keys and len(keys) == len(support[driver]), f"因素支撑为空或重复 {driver}")
        for key in keys:
            sku, _, ref = key.rpartition("/")
            require(sku in skus and key in questions and key in evidence and key not in withdrawn,
                    f"因素支撑越界或已撤回 {key}")
            item, doc = questions[key], data["docs"][sku]
            groups = doc["groups"]
            direct = {p: edge["anchors"] for p, edge in item["links"]["edges"].items()
                      if edge["role"] == "直接回应"}
            require(doc["identity"]["sku"] == sku
                    and groups["demand"]["value"]["directions"].get(ref) == item["source"] == evidence[key]["source"]
                    and groups["links"]["value"]["rows"].get(ref) == item["links"]
                    and direct and direct == evidence[key]["direct"] and driver in evidence[key]["codes"],
                    f"购买问题或回应与原始单款不符 {key}")
            counts["support_edges"] += 1
    for key, item in evidence.items():
        codes = item["codes"]
        require(len(codes) == len(set(codes)) and all(key in support.get(code, ()) for code in codes),
                f"购买问题反向引用失效 {key}")
    for key in withdrawn:
        require(key in evidence and evidence[key]["status"] == "withdrawn" and not evidence[key]["direct"],
                f"支撑未撤回 {key}")

    for field, entry in fields.items():
        driver = entry["driver"]
        require(driver in drivers and entry["segment"] and entry["members"], f"战场失去因素或市场 {field}")
        for sku, keys in entry["members"].items():
            require(sku in skus and members[sku]["segment"] == entry["segment"]
                    and keys and len(set(keys)) == len(keys) and set(keys) <= support[driver]
                    and all(k.rpartition("/")[0] == sku for k in keys),
                    f"战场与机型、市场或购买问题不符 {field}/{sku}")
            counts["field_edges"] += len(keys)

    for sku, edges in peers.items():
        seen = {sku}
        for edge in edges:
            target, refs = edge["sku"], edge["fields"]
            require(target in skus and target not in seen and len(set(refs)) == len(refs),
                    f"竞品越界、自指或重复 {sku}/{target}")
            seen.add(target)
            for field in refs:
                require(field in fields and {sku, target} <= fields[field]["members"].keys(),
                        f"竞品引用非共同战场 {sku}/{target}/{field}")
            counts["peer_edges"] += 1
    return dict(counts, role_links=len(roles), market_only=len(members) - len(skus))


def _weekly_change(data):
    """Perturb one observed, positive record in a copy; keep its original identifiers."""
    members = data["markets"]["members"]
    active = {sku for field in data["fields"]["fields"].values() for sku in field["members"]}
    recent = set(data["markets"]["periods"]["recent"])
    options = []
    for i, row in enumerate(data["weekly"]):
        sku = row["model_code"]
        if sku not in members or members[sku]["price"] is None or row["period_label"] not in recent:
            continue
        try:
            units = Decimal(str(row["quantity_units"]))
            amount = Decimal(str(row["amount_cny"]))
        except InvalidOperation:
            continue
        if not (units.is_finite() and amount.is_finite() and units > 0 and amount > 0):
            continue
        prior = members[sku]["recent"]
        updated = (Decimal(prior["priced_amount"]) + 2 * amount) / (prior["priced_units"] + units)
        if not members[sku]["spec"]:
            continue
        cuts = limits(data["config"]["market"]["price_cuts"], members[sku]["spec"])
        crosses = bisect_right(cuts, updated) != members[sku]["price_band"]
        options.append((sku in active, crosses, row["period_label"], units, sku, str(row["channel"]), i, amount))
    if not options:
        return None
    _, _, period, units, sku, channel, i, amount = max(options)
    weekly = list(data["weekly"])
    old = weekly[i]
    new = dict(old, quantity_units=str(2 * units), amount_cny=str(3 * amount))
    if old.get("average_price_cny") is not None:
        new["average_price_cny"] = str((3 * amount / (2 * units)).quantize(Decimal("0.01")))
    weekly[i] = new
    return dict(data, weekly=weekly), dict(sku=sku, period=period, channel=channel,
                                          units_delta=str(units), amount_delta=str(2 * amount),
                                          before=fingerprint(old), after=fingerprint(new))


def _withdraw_change(data):
    """Prefer a sole field support, making stale references observable."""
    options = [(len(keys), -len(entry["members"]), min(keys))
               for entry in data["fields"]["fields"].values()
               for keys in entry["members"].values()]
    if not options:
        options = [(len(v["members"]), 0, min(v["members"])) for v in data["values"]["drivers"].values()]
    if not options:
        return None
    key = min(options)[2]
    return dict(data, withdraw=[*data.get("withdraw", []), key]), dict(question=key)


def _match(expected, actual, label):
    hashes = {}
    for stage in _STAGES:
        hashes[stage] = fingerprint(actual[stage])
        require(fingerprint(expected[stage]) == hashes[stage], f"{label}结果不一致 {stage}")
    return hashes


def _difference(base, fresh):
    summary = {}
    for stage, table in _TABLES.items():
        left, right = base[stage][table], fresh[stage][table]
        changed = sorted(k for k in (left.keys() | right.keys())
                         if k not in left or k not in right or left[k] != right[k])
        summary[stage] = dict(changed=len(changed), sample=changed[:5], ids_sha256=fingerprint(changed))
    return summary


def _trial(data, event, change):
    if change is None:
        return dict(state="pending", reason="缺少可用的量价记录" if event == "weekly" else "没有可撤回的支撑")
    candidate, ref = change
    stages = _DEPENDENCIES[event]
    # Reuse the independent branch, recompute the entire affected branch, then
    # compare against all five rebuilt stages using the same frozen value plan.
    partial = _rebuild(candidate, stages)
    fresh = {**candidate, **partial}
    _trace(fresh)
    forward = _match(_rebuild(candidate, _STAGES), fresh, event + " 增量与全量重建")
    changes = _difference(data, fresh)
    if event == "weekly":
        sku = ref["sku"]
        require(changes["markets"]["changed"] == 1, "单行成交变更波及无关机型或未生效")
        for window in ("recent", "history"):
            old = data["markets"]["members"][sku][window]
            new = fresh["markets"]["members"][sku][window]
            require(new["units"] - old["units"] == Decimal(ref["units_delta"])
                    and Decimal(new["amount"]) - Decimal(old["amount"]) == Decimal(ref["amount_delta"]),
                    f"量价变更未正确反映到对应机型 {sku} {window}")
    else:
        old, new = data["values"]["questions"], fresh["values"]["questions"]
        require(changes["values"]["changed"] and old.keys() == new.keys()
                and {k for k in old if old[k] != new[k]} == {ref["question"]},
                "撤回未生效或误改无关购买问题")

    # Start with the changed outputs and restore only the changed input.
    restored = {**data, **partial}
    restored.update(_rebuild(restored, stages))
    backward = _match(data, restored, event + " 回退与原始基线")
    return dict(state="verified", input=ref, rebuilt=list(stages), reused=sorted(set(_STAGES) - set(stages)),
                changes=changes, forward=forward, rollback=backward)


def _report(data):
    links = _trace(data)
    baseline = _match(data, _rebuild(data, _STAGES), "基线重建")
    trials = dict(weekly=_trial(data, "weekly", _weekly_change(data)),
                  withdraw=_trial(data, "withdraw", _withdraw_change(data)))
    return dict(schema="category-chain-check-v1", scope=data["scope"], review_status="candidate",
                confidence="候选", baseline=baseline, links=links, trials=trials,
                limits="本批次固定语义方案的阶段级重算与回退。未验证其他品类、在线更新或模型重新归纳。")


def generate(data, ask, workers):
    return _report(data)


def verify(result, data):
    expected = _report(data)
    require(fingerprint(result) == fingerprint(expected), "重放证据、范围或检查结果不一致")
    passed = sum(t["state"] == "verified" for t in result["trials"].values())
    return dict(expected["links"], baseline_stages=len(_STAGES), verified_trials=passed,
                pending_trials=len(result["trials"]) - passed)
