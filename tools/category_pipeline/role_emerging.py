"""Supply observations. A present-day product profile is not a historical claim."""
from bisect import bisect_right
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
import re
from typing import TypedDict

from intake import require
from role_diff import registered
from run import fingerprint
import segment_market as market
from market_policy import limits


class Inputs(TypedDict):
    scope: dict
    pins: dict
    basis: dict
    market: dict
    weekly: list
    policy: dict
    previous: dict | None


class Snapshot(TypedDict):
    schema: str
    scope: dict
    source: dict
    rules: dict
    anchors: list
    groups: dict
    unplaced: list
    confidence: str
    review_status: str


def group_key(node):
    item = node["market"]
    return fingerprint([item["spec"], item["capacity_band"]]) if item["spec"] else None


def date_key(raw):
    m = re.fullmatch(r"(?:(\d{4})年(\d{1,2})周|(\d{2}|\d{4})-?W(\d{1,2}))", str(raw).strip())
    if m:
        y, w = int(m[1] or m[3]), int(m[2] or m[4])
        try:
            return date.fromisocalendar(y if y >= 100 else 2000 + y, w, 1).isoformat()
        except ValueError:
            pass
    return None


def rules(data):
    cfg, policy = data["market"], data["policy"]
    weeks = market.calendar(cfg, data["weekly"])["history"]
    require(weeks and all(type(x) is int and x > 0 for x in policy["windows"]), "窗口无效")
    dates = [market._week(w) for w in weeks]
    require(dates == sorted(dates), "观察期乱序")
    available = {market._week(x["period_label"]) for x in data["weekly"]}
    widths = [w for w in sorted(set(policy["windows"]) | {cfg["recent_weeks"]})
              if w * 2 <= len(dates) and all(dates[-1] - timedelta(weeks=i) in available for i in range(2 * w))]
    # A gap is not an observed zero.
    n = len(weeks) // 2
    split = dates[n].isoformat() if n and len(available) == len(dates) and (
        dates[-1] - dates[0]).days == 7 * (len(dates) - 1) else None
    return dict(periods=weeks, windows=widths, start=dates[0].isoformat(), split=split,
                end=dates[-1].isoformat(), channels=sorted(cfg["channels"]), cuts=cfg["price_cuts"],
                base=cfg["recent_weeks"], policy=policy, capacity=cfg.get("capacity_cuts", []),
                spec=cfg["spec_fields"], unit=cfg.get("capacity_unit"))


def _timeline(rows, r):
    seen, paid = set(), defaultdict(list)
    for item in rows:
        key = item["period_label"], item["channel"]
        require(key not in seen, "周渠道重复")
        seen.add(key)
        qty, amt = market._number(item["quantity_units"]), market._number(item["amount_cny"])
        if qty and amt and qty > 0 and amt > 0:
            require(qty == int(qty), "销量非整数")
            paid[key[0]].append((int(qty), amt))
    return {w: [sum(x for x, _ in paid[w]), str(sum(y for _, y in paid[w]))]
            for w in r["periods"] if w in paid}


def _item(node, weekly, r):
    identity = node["identity"]
    param = registered(node, r["policy"]["week_field"])
    stamp = date_key(param["value"]) if param else None
    if stamp and (stamp > r["end"] or stamp in r["policy"]["unverified"]):
        stamp = None
    timeline = _timeline(weekly, r)
    first = min(timeline, default=None)
    if stamp and first and stamp > date_key(first):
        stamp = None
    return dict(brand=identity["brand"], model=identity["model"], registered=stamp, date_source=param,
                weekly=timeline, first=first, positioning=sorted(node["position"]["refs"]),
                unassigned=node["unassigned"], source=node["source_sha256"])


def _evidence(n, topics):
    """The key components are typed separately. They never depend on display names."""
    for q, f in n["fields"].items():
        if not f["active"]:
            continue
        yield ("active", q), f["active"]
        if f["level"] == "lead":
            yield ("lead", q), f["active"]
        for k, edge in f["paths"].items():
            if edge["basis"] == "standard":
                yield ("path", q, k), edge["standards"]
                if f["level"] == "lead" and any(n["reasons"][h]["role"] == "核心" for h in edge["reasons"]):
                    yield ("focus", q, k), edge["standards"]
    for code, card in n["cards"].items():
        if card["standards"]:
            yield ("local", code), card["standards"]
        elif card["claim_leads"]:
            yield ("lookup", code), card["claim_leads"]
    for q, topic in topics.items():
        for code, value in topic.get("signals", []):
            measured = registered(n, code)
            if measured and measured["value"] == str(value):
                yield ("config", q, code, str(value)), [measured["ref"]]


def _period(items, dates, cuts):
    result = {}
    for s, node in items.items():
        paid = [node["weekly"][w] for w in dates if w in node["weekly"]]
        if paid:
            qty = sum(v for v, _ in paid)
            amount = sum(Decimal(y) for _, y in paid)
            result[s] = [bisect_right(cuts, amount / qty), qty, str(amount)]
    return result


def windows(items, r, spec=None):
    weeks = r["periods"]
    cuts = limits(r["cuts"], spec)
    return {str(width): [_period(items, weeks[-2 * width:-width], cuts),
                         _period(items, weeks[-width:], cuts)] for width in r["windows"]}


def compare(group, width, band, *keys):
    """One market, including optional intersections. Return identities, not additive shares."""
    require(keys, "需要至少一个观察对象")
    pool = {s for s in group["items"] if all(s in group["tracks"].get(fingerprint(k), {}).get("refs", {})
                                             for k in keys)}
    old, now = group["windows"][str(width)]
    def side(rows):
        total = {s for s, v in rows.items() if v[0] == band}
        members = total & pool
        return dict(skus=sorted(members), total=len(total), units=sum(rows[s][1] for s in members),
                    market_units=sum(rows[s][1] for s in total),
                    brands=sorted({group["items"][s]["brand"] for s in members if group["items"][s]["brand"]}))
    left, right = side(old), side(now)
    entry = set(right["skus"]) - set(left["skus"])
    gone = set(left["skus"]) - set(right["skus"])
    return dict(before=left, after=right, moved_in=sorted(entry & old.keys()), moved_out=sorted(gone & now.keys()),
                unseen_before=sorted(entry - old.keys()), no_longer_seen=sorted(gone - now.keys()))


def _surges(items, tracks, panels):
    result = {}
    for width, (old, now) in panels.items():
        out = []
        for code, row in sorted(tracks.items()):
            if row["key"][0] != "path":
                continue
            sides = []
            for cross in (old, now):
                side = defaultdict(set)
                for s in row["refs"].keys() & cross.keys():
                    side[cross[s][0]].add(s)
                sides.append(side)
            def brands(ids):
                return {items[s]["brand"] for s in ids if items[s]["brand"]}
            for band, right in sorted(sides[1].items()):
                left = sides[0][band]
                if len(right) > len(left) and len(brands(right)) > len(brands(left)):
                    entered = right - left
                    out.append(dict(track=code, band=band, moved=sorted(entered & old.keys()),
                                    unseen=sorted(entered - old.keys()), exited=sorted(left - right)))
        result[width] = out
    return result


def market_view(group, band, *keys):
    """Vary the window without changing the cut-off, the price cell or the supplied evidence."""
    views = {w: compare(group, w, band, *keys) for w in group["windows"]}
    deltas = [len(x["after"]["skus"]) - len(x["before"]["skus"]) for x in views.values()]
    if not views:
        note = "insufficient"
    elif max(deltas) <= 0:
        note = "no_growth"
    elif min(deltas) <= 0:
        note = "unstable"
    elif all(not x["unseen_before"] for x in views.values()):
        note = "migration_only"
    else:
        note = "verify_entry"
    return dict(windows=views, assessment=note)


def inspect_candidate(graph, basis, tag, key):
    """Retrieve counterevidence by identity, not by looking for topic words in short excerpts."""
    require(fingerprint(basis["scope"]) == fingerprint(graph["scope"]), "证据批次不符")
    g = graph["groups"][tag]
    row = g["tracks"][fingerprint(key)]
    review = g["checks"].get(fingerprint(key))
    require((row["observation"]["status"] == "candidate") == bool(review), "候选缺独立检查或检查错配")
    alternative = {}
    for s in row["observation"]["earlier_alternatives"]:
        node = basis["profiles"][s]
        require(node["source_sha256"] == g["items"][s]["source"], "旧款来源变化")
        alternative[s] = {k: {"text": slot.get("description"), "ref": slot["evidence_id"]}
                          for k, slot in node["sources"].items() if slot["kind"] == "positioning"}
    return dict(decision=review["decision"] if review else row["observation"]["status"],
                observation=row["observation"], history=row["history"], references=row["refs"],
                earlier_positioning=alternative, checks=review)


def _cohorts(items, r):
    result = {k: [] for k in ("prior", "early", "late", "unknown")}
    for s, item in items.items():
        stamp = item["registered"]
        key = ("unknown" if not stamp or not r["split"] else "prior" if stamp < r["start"]
               else "early" if stamp < r["split"] else "late")
        result[key].append(s)
    return result


def _proposal(items, row, cohorts, tracks):
    key = row["key"]
    before, after = (set(cohorts[t]) for t in ("early", "late"))
    left, right = (x & row["refs"].keys() for x in (before, after))
    brands = Counter(items[s]["brand"] for s in right if items[s]["brand"])
    def grows(ignore):
        def keep(xs):
            return {s for s in xs if items[s]["brand"] and items[s]["brand"] not in ignore}
        a, b, x, y = map(keep, (before, after, left, right))
        return bool(a and b and len(y) > len(x) and len(y) * len(a) > len(x) * len(b))
    weak = key[0] in ("config", "lookup", "active", "path")
    rising = grows(set()) if right else False
    tops = sorted(b for b in brands if brands[b] == max(brands.values()))
    robust = rising and len(brands) > 1 and all(grows({b}) for b in tops)
    peers = {}
    if key[0] in ("lead", "focus"):
        alternate = ("active", key[1]) if key[0] == "lead" else ("path", *key[1:])
        peers = tracks[fingerprint(alternate)]["refs"]
    checks = sorted(before & (peers.keys() - left))
    return dict(early=sorted(left), late=sorted(right), brands=sorted(brands), remove_largest=tops,
                rising=rising, robust=robust, earlier_alternatives=checks,
                status="context" if weak else "insufficient" if not before or not after
                else "candidate" if robust else "watch" if rising else "no_rise")


def _lineage(old, group, code, row, r, previous):
    """Only genuine new models can extend the conservative independent-snapshot supply streak."""
    def pause(reason):
        return dict(state=reason, streak=0)
    if not previous:
        return pause("baseline")
    last = previous["rules"]
    if not old or code not in old["tracks"]:
        return pause("first_observation")
    prior = old["tracks"][code]
    if previous["scope"]["fact_snapshot"] == previous["next_snapshot"]:
        stable = (prior["meaning"] == row["meaning"] and prior["refs"] == row["refs"]
                  and all(last[k] == r[k] for k in ("policy", "channels", "cuts")))
        return dict(state="same_material", streak=prior["history"]["streak"] if stable else 0)
    if (prior["meaning"] != row["meaning"] or last["end"] >= r["end"]
            or any(last[k] != r[k] for k in ("channels", "capacity", "spec", "unit", "policy", "cuts"))
            or any(old["items"][s][k] != group["items"][s][k]
                   for s in old["items"].keys() & group["items"].keys() for k in ("model", "brand"))):
        return pause("incomparable")
    prev, curr = set(prior["refs"]), set(row["refs"])
    changes = curr - prev
    entrants = {s for s in changes if s not in previous["known"] and group["items"][s]["brand"] and
                group["items"][s]["first"] and
                last["end"] < (group["items"][s]["registered"] or "") <= r["end"]}
    overlap = changes & old["items"].keys()
    altered = {s for s in overlap if old["items"][s]["source"] != group["items"][s]["source"]}
    supported = (curr & prev) | entrants
    brands = {group["items"][s]["brand"] for s in supported} - {"", None}
    real = (row["key"][0] in ("local", "focus", "lead") and entrants and len(brands) >= 2 and
            len(supported) > len(prev) and len(supported)*len(old["items"]) > len(prev)*len(group["items"]))
    streak = prior["history"]["streak"] + 1 if real else 0
    return dict(state="supply_expansion" if streak >= 2 else "tracking", streak=streak,
                added=sorted(entrants), changed_material=sorted(altered), unverified=sorted(changes-entrants-altered),
                removed=sorted(prev-curr))


def generate(data: Inputs, keys: list[str]) -> Snapshot:
    basis, r = data["basis"], rules(data)
    nodes = basis["profiles"]
    require(keys and len(set(keys)) == len(keys) and set(keys) <= nodes.keys(), "观察名单错误")
    selected = {group_key(nodes[s]) for s in keys} - {None}
    members, weekly = defaultdict(dict), defaultdict(list)
    for s, node in sorted(nodes.items()):
        if (tag := group_key(node)) in selected:
            members[tag][s] = node
    for item in data["weekly"]:
        weekly[item["model_code"]].append(item)
    previous = data.get("previous")
    if previous:
        require(all(previous["scope"][k] == data["scope"][k] for k in ("category_code", "project_id")),
                "不得跨项目或品类追踪")
        previous = dict(previous, known={s for x in previous["groups"].values() for s in x["items"]} |
                        set(previous["unplaced"]),
                        next_snapshot=data["scope"]["fact_snapshot"])
    groups = {}
    for tag, docs in sorted(members.items()):
        items = {s: _item(n, weekly[s], r) for s, n in docs.items()}
        tracks = {}
        for s, n in docs.items():
            for key, refs in _evidence(n, basis["topics"]):
                meaning = [basis["topics"].get(k, basis["catalogue"].get(k)) for k in key[1:]]
                entry = tracks.setdefault(fingerprint(key), dict(key=list(key), refs={}, meaning=fingerprint(meaning)))
                entry["refs"][s] = sorted(refs)
        cohorts = _cohorts(items, r)
        sample = next(iter(docs.values()))["market"]
        frame = windows(items, r, sample["spec"])
        group = dict(spec=sample["spec"], size=sample["capacity_band"], items=items, cohorts=cohorts,
                     tracks=tracks, windows=frame, surges=_surges(items, tracks, frame))
        prior = previous["groups"].get(tag) if previous else None
        for code, row in tracks.items():
            row["observation"] = _proposal(items, row, cohorts, tracks)
            row["history"] = _lineage(prior, group, code, row, r, previous)
        group["retired"] = sorted(prior["tracks"].keys() - tracks.keys()) if prior else []
        groups[tag] = group
    return Snapshot(schema="emerging-supply-v1", scope=deepcopy(data["scope"]), source=deepcopy(data["pins"]), rules=deepcopy(r),
                    anchors=sorted(keys), groups=groups, unplaced=sorted(s for s in keys if not group_key(nodes[s])),
                    review_status="candidate", confidence="fixed_profile_supply_only")
