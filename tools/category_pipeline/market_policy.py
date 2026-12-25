"""Compile the approved market definitions once for full and incremental analysis."""
from decimal import Decimal, InvalidOperation
from typing import NotRequired, TypedDict


class MarketPolicy(TypedDict):
    spec_fields: list[str]
    base_markets: list[dict]
    overrides: list[dict]
    price_cuts: dict[str, list]
    channels: list[str]
    periods: list[str]
    recent_weeks: int
    capacity_field: NotRequired[str]
    capacity_unit: NotRequired[str]
    capacity_cuts: NotRequired[list]
    boundary_gap: NotRequired[float]
    minimum_peer_price_ratio: NotRequired[float]


def target(sku, params, rules, overrides):
    """Resolve exactly one base market. Only an explicit approved rule can match a missing value."""
    def value(v):
        return str(v).strip() if v is not None else ""

    selected = {o["market"] for o in overrides if o.get("sku", sku) == sku and o["when"]
                and all(k in params and value(params[k]) == value(v) for k, v in o["when"].items())}
    if not selected:
        spec = [value(params.get(k)) for k in rules["spec_fields"]]
        if any(v.casefold() in {"", "-", "null", "未知"} for v in spec):
            return None
        selected = {m["name"] for m in rules["base_markets"]
                    if any([value(v) for v in row] == spec for row in m["specs"])}
    return next(iter(selected)) if len(selected) == 1 else None


def limits(cuts, spec):
    """A legacy single scale is valid only for single-scale plans."""
    raw = cuts[spec] if isinstance(cuts, dict) else cuts
    try:
        values = [Decimal(str(n)) for n in raw]
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("价格界值无效") from exc
    if (not isinstance(raw, list) or not all(x.is_finite() and x > 0 for x in values)
            or values != sorted(set(values))):
        raise ValueError("价格界值须为递增正数")
    return values


def compile_market(rules, basis, periods, overrides=(), *, recent_weeks=4) -> MarketPolicy:
    """Inputs are a pinned segmentation, its definitions, and an independently verified weekly calendar."""
    fields = rules["spec_fields"]
    markets = [dict(name=row["name"], specs=row["specs"]) for row in rules["base_markets"]]
    names = {m["name"] for m in markets}
    if (not names or len(names) != len(markets) or not fields or len(fields) != len(set(fields))
            or not periods or list(periods) != sorted(set(periods)) or not basis["channels"]
            or type(recent_weeks) is not int or recent_weeks <= 0):
        raise ValueError("市场目录、渠道或期间无效")
    cuts = dict(basis["cuts"])
    for rule in overrides:
        name = rule["market"]
        if rule.get("compare_actual") and name and name not in names and not cuts.get(name):
            # A registered actual-price exception can have no semantic battlefield catalogue.
            markets.append(dict(name=name, specs=[]))
            names.add(name)
        if name not in names or not rule["when"]:
            raise ValueError("市场例外超出目录")
        if rule.get("compare_actual"):
            if cuts.get(name):
                raise ValueError("实价规则与既有价带冲突")
            cuts[name] = []
    if names != cuts.keys():
        raise ValueError("价格规则未覆盖全部基础市场")
    for m in markets:
        limits(cuts, m["name"])
        if any(len(s) != len(fields) for s in m["specs"]):
            raise ValueError("规格维度不一致")
    policy = MarketPolicy(spec_fields=fields, base_markets=markets, overrides=list(overrides),
                          price_cuts=cuts, periods=list(periods), channels=list(basis["channels"]),
                          recent_weeks=recent_weeks)
    # Retain only explicitly declared dimensions. Never infer a unit from the product category.
    for key in ("capacity_field", "capacity_unit", "capacity_cuts", "minimum_peer_price_ratio", "boundary_gap"):
        if rules.get(key) is not None:
            policy[key] = rules[key]
    return policy
