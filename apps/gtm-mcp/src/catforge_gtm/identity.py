"""Resolve only authorized identities. Never infer a suffix from a capacity."""
import re
from typing import Literal

from .catalog import Product, Record, Text, normalized
from .categories import RoutingError


class Option(Record):
    category_code: Text
    sku: Text
    model: Text
    brand: str | None
    version: Text


class Selection(Record):
    status: Literal["choose_model"] = "choose_model"
    question_id: Literal["PR-05", "CI-04", "CR-05", "CR-06", "CR-07", "BA-05"] | None = None
    requested: Text | None = None
    field: Text
    options: tuple[Option, ...]
    next_checks: tuple[Text, ...] = ()
    manager_report: Text

    def text(self):
        return self.manager_report


def _clean(value):
    return re.sub(r"\s+", "", normalized(value))


def _alias(product: Product, value: str, refrigerator: bool):
    brand = _clean(product.brand or "")
    model = _clean(product.model)
    if not brand or not value.startswith(brand):
        return False
    suffix = value[len(brand):]
    if suffix == model:
        return True
    number = re.fullmatch(r"([1-9]\d{1,3})(?:l|升)?(?:冰箱)?", suffix)
    return bool(refrigerator and number and re.match(rf"^[a-z]+-{number[1]}(?!\d)", model))


def candidates(snapshots, field, value, lookup, category=None):
    """Exact selected key takes priority over alternate keys, then brand aliases."""
    matches = [[], [], []]
    clean = _clean(value)
    for code, snap in snapshots.items():
        if category and code != category:
            continue
        cat = snap.catalog
        grant = cat.grant
        if (not grant.own and field != "product") or (field in ("sku", "product") and not grant.evidence):
            continue
        allowed = grant.own if field in ("own", "sibling") else grant.competitors
        if field in ("sku", "product"):
            allowed = grant.own | grant.competitors
        for sku in sorted(allowed & cat.products.keys()):
            item = cat.products[sku]
            exact = (value == sku, clean == _clean(item.model))
            if any(exact):
                priority = 0 if exact[int(lookup == "model")] else 1
            elif _alias(item, clean, code == "REFRIGERATOR"):
                priority = 2
            else:
                continue
            matches[priority].append(Option(category_code=code, sku=sku, model=item.model,
                                            brand=item.brand, version=snap.version))
    return next((row for row in matches if row), [])


def role_bound_models(snapshots, query, values):
    """Resolve a model set only when every full name has one authorised role.

    The agent may reverse the pair. Never expand a shortened name, infer a
    category, or change the set of subjects to repair this type of error.
    """
    if not query.plan or not query.compact or query.lookup != "model":
        return None
    peers, own, codes = [], [], set()
    for value in values:
        if not value:
            return None
        choices = candidates(snapshots, "sku", value, "model", query.category_code)
        if len(choices) != 1:
            return None
        match = choices[0]
        if _clean(value) not in (_clean(match.model), _clean((match.brand or "") + match.model)):
            return None
        grant = snapshots[match.category_code].catalog.grant
        if (match.sku in grant.own) == (match.sku in grant.competitors):
            return None
        codes.add(match.category_code)
        (own if match.sku in grant.own else peers).append(value)
    if len(codes) == 1 and len(peers) == 1 and own:
        return peers[0], own
    return None


def resolve(snapshots, query):
    """Resolve each side independently. Only change lookup after resolving every side."""
    category = getattr(query, "category_code", None)
    if category and category not in snapshots:
        raise RoutingError("当前服务没有开放此品类，请核对 category_code。")
    fields = {k: getattr(query, k, None) for k in ("own", "sibling", "competitor", "sku")}
    updates = {}
    codes = set()
    for field, value in fields.items():
        if not value:
            continue
        choices = candidates(snapshots, field, value, query.lookup, category)
        if not choices:
            if not getattr(query, "compact", False):
                return query
            raise RoutingError("未匹配授权机型。请核对品类、我品/竞品角色和完整型号，不能据此认定没有成交。")
        if len(choices) > 1:
            if not getattr(query, "compact", False) and all(_clean(x.model) == _clean(value) for x in choices):
                return query
            if len({x.category_code for x in choices}) > 1:
                raise RoutingError("多个品类存在相同型号，请指定 category_code。")
            if query.version and choices[0].version != query.version:
                raise RoutingError("版本与当前品类不符，请重新查询。")
            opts = tuple(choices[:12])
            listing = "、".join(f"{x.brand or ''} {x.model}（{x.sku}）" for x in opts)
            return Selection(field=field, options=opts, manager_report=(
                f"对应多款授权机型，共{len(choices)}款。请确认完整型号或商品链接，不能自行选款。候选有 {listing}"))
        one = choices[0]
        codes.add(one.category_code)
        updates[field] = one.sku
    if len(codes) > 1:
        raise RoutingError("两个机型不属于同一品类。")
    if hasattr(query, "category_code") and codes:
        updates["category_code"] = next(iter(codes))
    return query.model_copy(update={**updates, "lookup": "sku"})
