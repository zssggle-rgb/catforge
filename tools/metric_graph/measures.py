"""Read-only materialization for versioned pool indicators. No inference from unreported rows."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from tools.fact_graph.review import hash_of
from .bands import band_label, market_index
from .bindings import _previous
from .indicators import SPECS
from .sources import _key, calendar_weeks, require, year_to_date


def number(x):
    return Decimal(str(x)) if x is not None else None


def rounded(x):
    return None if x is None else str(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def difference(a, b):
    return a - b if None not in (a, b) else None


def share(a, b):
    return Decimal(a) * 100 / b if a is not None and b and b > 0 else None


def total(values):
    data = [x for x in values if x is not None]
    return sum(data, Decimal(0)) if data else None


@dataclass(frozen=True)
class Measure:
    family: str
    keys: dict
    values: dict
    evidence: list
    coverage: dict


def windows(weeks):
    """Use whole, adjacent windows against the same cutoff. Never slide over missing weeks."""
    if not weeks or weeks[0][3:] != "01" or weeks != calendar_weeks(weeks[0], weeks[-1]):
        return {"requested": weeks}
    result = {"ytd": year_to_date(weeks[-1])}
    for count in (4, 13):
        if len(weeks) >= 2 * count:
            result[f"recent_{count}"] = weeks[-count:]
            result[f"prior_{count}"] = weeks[-2 * count:-count]
    return result


def trend(sku, channel, weeks, obs, window="requested"):
    points = [obs.get((sku, w, channel), {}) for w in weeks]
    units, revenue = ([number(r.get(k)) for r in points] for k in ("units", "revenue"))
    qty = total(units) if None not in units else None
    amount = total(revenue) if None not in revenue else None
    volume, prices = {}, {}
    for w, row in zip(weeks, points):
        prior = obs.get((sku, _previous(w), channel), {})
        base = number(prior.get("units"))
        delta = difference(number(row.get("units")), base)
        volume[w] = dict(delta=rounded(delta), growth_pct=rounded(share(delta, base)))
        prices[w] = rounded(difference(number(row.get("average_cny")), number(prior.get("average_cny"))))
    matched = [(q, a) for q, a in zip(units, revenue) if q is not None and a is not None]
    matched_qty = total(q for q, _ in matched)
    matched_amt = total(a for _, a in matched)
    return Measure("trend", dict(sku=sku, channel=channel, weeks=weeks, window=window),
                   dict(period_units=rounded(qty), period_revenue=rounded(amount),
                        weighted_price=rounded(amount / qty if qty and amount is not None else None),
                        weekly_change=volume, price_change=prices),
                   [r["evidence_id"] for r in points if r],
                   dict(reported_units=rounded(total(units)), reported_revenue=rounded(total(revenue)),
                        matched_weeks=len(matched), positive_weeks=sum(q is not None and q > 0 for q in units),
                        matched_price=rounded(matched_amt / matched_qty if matched_qty else None),
                        missing=[w for w, n in zip(weeks, units) if n is None],
                        missing_revenue=[w for w, a in zip(weeks, revenue) if a is None]))


def markets(roster, groups, obs, weeks, channels, basis, membership):
    stamp = hash_of(basis) if basis else None
    for ref, members in sorted(groups.items()):
        own = {sku for sku in members if roster[sku]["own"]}
        for channel in channels:
            previous, shares, ranks = None, {}, {}
            for week in weeks:
                data = {sku: obs.get((sku, week, channel), {}) for sku in sorted(members)}
                inputs = [r["evidence_id"] for r in data.values() if r]
                qty = {s: number(r["units"]) for s, r in data.items() if r.get("units") is not None}
                amounts = [number(r.get("revenue")) for r in data.values()]
                size = total(qty.values())
                coverage = dict(members=len(members), reported=len(qty), amounts=len(amounts)-amounts.count(None),
                                scope="reported_members_only", full_market=False)
                keys = dict(group=ref, week=week, channel=channel)
                if ref.startswith("battlefield:"):
                    rivals = [n for s, n in qty.items() if s not in own]
                    yield Measure("battle", keys, dict(
                        battle_units=rounded(size), battle_share=rounded(share(total(qty.get(s) for s in own), size)),
                        battle_rivals=sum(q > 0 for q in rivals) if rivals else None,
                        battle_coverage=rounded(share(len(own), len(members)))), inputs, coverage)
                    continue
                brands, bands = Counter(), Counter()
                for sku, n in qty.items():
                    brands[roster[sku]["brand_name"]] += n
                    price = number(data[sku]["average_cny"])
                    bands[band_label(basis, membership.get(sku), channel, price)] += n
                coverage.update(band_basis=stamp, band_period=basis["period"] if basis else None)
                if stamp:
                    inputs.append(stamp)
                order = {}
                for i, n in enumerate(sorted(qty.values(), reverse=True), 1):
                    order.setdefault(n, i)
                positions = {s: order[q] for s, q in qty.items()}
                ratios = {s: share(q, size) for s, q in qty.items()}
                comparable = _previous(week) == previous and ratios.keys() == shares.keys() and bool(qty)
                values = dict(sample_units=rounded(size), sample_revenue=rounded(total(amounts)),
                              unit_share={s: rounded(n) for s, n in ratios.items()}, unit_rank=positions,
                              brand_cr_three=rounded(share(sum(sorted(brands.values(), reverse=True)[:3]), size)),
                              price_bands={s: rounded(n) for s, n in sorted(bands.items())},
                              share_change={s: rounded(difference(n, shares[s])) for s, n in ratios.items()}
                              if comparable else None,
                              rank_change={s: ranks[s] - n for s, n in positions.items()} if comparable else None)
                yield Measure("market", keys, values, inputs, dict(coverage, previous=previous if comparable else None))
                previous, shares, ranks = week, ratios, positions


def quotes(listings):
    groups = defaultdict(lambda: defaultdict(list))
    for r in listings:
        if (r["conflicting_quotes"] or r["role"] not in ("official", "channel") or
                r["active"] == "0" or r["stock"] == "0" or not all(_key(r[k]) for k in ("shop", "platform"))):
            continue
        for field in ("page_cny", "monitored_hand_cny"):
            if r[field] is not None:
                key = r["sku"], r["platform"], field, r["day"]
                groups[key][r["role"]].append((number(r[field]), r["evidence_id"]))
    last = {}
    for (sku, platform, field, day), roles in sorted(groups.items()):
        keys = dict(sku=sku, platform=platform, field=field, day=day)
        prices = {role: min(offers)[0] for role, offers in roles.items()}
        change = {}
        for role, value in prices.items():
            key = sku, platform, field, role
            if key in last:
                start, old = last[key]
                change[role] = dict(start=start, delta=rounded(value-old))
            last[key] = day, value
        official, channel = prices.get("official"), prices.get("channel")
        gap = difference(channel, official)
        yield Measure("quotes", keys, dict(official_price=rounded(official), channel_price=rounded(channel),
                      lowest_price=rounded(min(prices.values())), channel_gap=rounded(gap),
                      inversion=gap < 0 if gap is not None else None, quote_change=change or None),
                      sorted(ref for rows in roles.values() for _, ref in rows),
                      dict(basis="observed_quotes_only", eligibility="unknown"))


def products(a, b, profiles, evidence):
    left, right = profiles[a], profiles[b]
    def known(v):
        return v is not None and (not isinstance(v, str) or _key(v) is not None)
    x, y = left["attributes"], right["attributes"]
    common = sorted(k for k in x.keys() & y.keys() if known(x[k]) and known(y[k]))
    diff = {k: [x[k], y[k]] for k in common if x[k] != y[k]}
    def claims(r):
        return {_key(c["title"]) or _key(c["description"]) for c in r["claims"]}
    u, v = claims(left), claims(right)
    return Measure("products", dict(anchor=a, peer=b, periods=[left["period"], right["period"]]),
                   dict(config_difference=diff if common else None,
                        config_similarity=rounded(share(len(common)-len(diff), len(common))),
                        claim_difference=dict(anchor=sorted(u-v), peer=sorted(v-u))),
                   [evidence, hash_of(left), hash_of(right)], dict(common_fields=common, semantic=False))


def competition(pair, profiles, obs, weeks, channels):
    a, b = pair["anchor"], pair["peer"]
    yield products(a, b, profiles, pair["evidence_id"])
    for channel in channels:
        last, previous, refs = None, None, []
        for week in weeks:
            left, right = obs.get((a, week, channel)), obs.get((b, week, channel))
            if not left or not right:
                continue
            qty = difference(number(left["units"]), number(right["units"]))
            price = difference(number(right["average_cny"]), number(left["average_cny"]))
            adjacent = _previous(week) == last
            inputs = [left["evidence_id"], right["evidence_id"]]
            yield Measure("competition", dict(anchor=a, peer=b, channel=channel, week=week),
                          dict(pair_volume=rounded(qty), pair_price=rounded(price),
                               pair_shift=rounded(difference(qty, previous)) if adjacent else None),
                          [pair["evidence_id"], *inputs, *(refs if adjacent else [])],
                          dict(relationship="upstream_only", approved_for_new_period=False))
            last, previous, refs = week, qty, inputs


def evaluate(graph, roster, ledger, ev, weeks, sources):
    obs = {(r["sku"], r["week"], r["channel"]): r for r in ledger}
    channels = sorted({r["channel"] for r in ledger})
    profiles = ev.pool["profiles"]
    groups = defaultdict(set, {"pool": set(roster)})
    for edge in graph.edges.values():
        if edge["kind"] == "member_of":
            groups[edge["to"]].add(edge["from"][4:])
    yield from markets(roster, groups, obs, weeks, channels, ev.domain.get("segmentation"), market_index(graph))
    for label, period in windows(weeks).items():
        for channel in channels:
            for sku in sorted(roster):
                yield trend(sku, channel, period, obs, label)
    yield from quotes(n["data"] for n in graph.nodes.values() if n["kind"] == "listing")
    for pair in ev.domain["ranks"]:
        yield from competition(pair, profiles, obs, weeks, channels)
    reported = Counter((r["week"], r["channel"]) for r in ledger if r["units"] is not None)
    dates = {k: v.get("cutoff") for k, v in sources.items() if v.get("rows")}
    dates["retail"] = max((r["week"] for r in ledger), default=None)
    dates["scope"] = max((r["imported_at"] for r in roster.values() if r["imported_at"]), default=None)
    dates["manufacturer_profiles"] = max(v["period"] for v in profiles.values())
    for channel in channels:
        for w in weeks:
            data = [r for r in ledger if (r["week"], r["channel"]) == (w, channel)]
            n = reported[w, channel]
            yield Measure("quality", dict(channel=channel, week=w),
                          dict(claim_coverage=rounded(share(len(profiles), len(roster))),
                               weekly_coverage=rounded(share(n, len(roster))), missing_units=len(roster)-n,
                               duplicate_rows=sum(r["excluded"] for r in data), source_dates=dates),
                          [r["evidence_id"] for r in data], dict(eligible=len(roster), reported=n))


def results(graph, roster, ledger, ev, weeks, sources):
    columns = defaultdict(set)
    for spec in SPECS:
        columns[spec.output].add(spec.code)
    for row in evaluate(graph, roster, ledger, ev, weeks, sources):
        require(row.values.keys() == columns[row.family], "Unexpected measure output")
        yield dict(**graph.scope, **vars(row), confidence="observations_only",
                   evidence_id=hash_of([graph.scope["batch_id"], row.family, row.keys, row.evidence]))
