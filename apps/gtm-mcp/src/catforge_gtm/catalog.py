"""Authorized SKU lookup on one immutable fact snapshot. No transport dependencies."""

import hashlib
import json
import unicodedata
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, model_validator

Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class ProductScope(Record):
    instance: Text
    source_id: Text
    project_id: Text
    category_code: Text
    snapshot: Text
    fact_manifest_hash: Digest


class Scope(ProductScope):
    period: Text
    algorithm: Text


class Grant(Record):
    own: frozenset[Text] = Field(min_length=1)
    competitors: frozenset[Text] = frozenset()
    evidence: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def separate(self):
        if self.own & self.competitors:
            raise ValueError("角色清单重叠")
        return self


MAX_OWN = 500


class Query(Record):
    competitor: Text = Field(max_length=256, description="授权范围内的竞品编码或完整型号，保留后缀")
    lookup: Literal["sku", "model"] = "sku"
    own_skus: list[Text] | None = Field(default=None, min_length=1, max_length=MAX_OWN,
                                        description="仅允许缩小责任清单，超过 500 款需分批指定")
    top_n: int = Field(default=10, ge=1, le=10, strict=True, description="两方原榜前 N 名，含并列")
    version: Text | None = Field(default=None, description="可选。追问时用上次返回的版本锁定数据")


class Fact(Record):
    evidence_id: Text
    kind: Literal["positioning", "selling_point", "parameter"]
    source: Text
    raw_row_id: str | None = None
    slot: int | None = None
    label: str | None = None
    value: str | float | int | bool | None = None
    period: str | None = None


class Material(Fact):
    """Extended column metadata. The T4 Fact schema stays unchanged."""

    kind: Literal["positioning", "selling_point", "parameter", "audience_text"]
    role: str | None = None
    display_rank: int | None = None
    tag: str | None = None
    source_time: str | None = None


class Offer(Record):
    """One matched monitoring observation. Never a channel transaction."""

    evidence_id: Text
    source: Text
    raw_row_id: Text
    platform: Text
    platform_sku: Text
    shop: str | None
    day: date
    # SQL timestamps without an offset are local wall times. Do not invent
    # UTC when publishing them, or claim they satisfy RFC 3339 date-time.
    collected_at: Annotated[datetime, WithJsonSchema({
        "type": "string",
        "description": "采价时间。无偏移量时为来源本地时间，时区未知。",
        "anyOf": [{"format": "date-time"},
                  {"pattern": r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?$"}],
    }, mode="serialization")]
    low_hand_price_cny: Decimal = Field(gt=0, max_digits=16, decimal_places=2)


class OfferDetail(Offer):
    goods_id: str | None = None
    hour: str | None = None
    page_price_cny: Decimal | None = None
    goods_promotion: str | None = None
    shop_discounts: str | None = None
    plat_discounts: str | None = None
    is_in_stock: str | None = None
    link_on_off: str | None = None


class Product(Record):
    sku: Text
    model: Text
    brand: str | None = None
    sub_brand: str | None = None
    node: Text
    source: str | None = None
    row_ids: tuple[str, ...] = ()
    facts: tuple[Fact, ...] = ()


class Weekly(Record):
    sku: Text
    week: Text
    channel: Text
    quantity: Decimal | None = Field(ge=0, max_digits=18, decimal_places=4)
    amount: Decimal | None = Field(ge=0, max_digits=22, decimal_places=4)
    source: Text
    evidence_id: Text
    row_ids: tuple[Text, ...] = ()
    content_sha256_counts: dict[Digest, Annotated[int, Field(gt=0, strict=True)]] = {}

    @model_validator(mode="after")
    def identity(self):
        require(not (self.row_ids and self.content_sha256_counts), "周表不能混用两种行标识")
        require(len(set(self.row_ids)) == len(self.row_ids), "周表来源行重复")
        return self


def require(condition: bool, message: str):
    if not condition:
        raise ValueError(message)


def canonical_hash(value) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def verified_lines(path: Path, expected: str):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for line in stream:
            digest.update(line)
            yield json.loads(line)
    require(digest.hexdigest() == expected, "图文件摘要不符")


def known(value):
    if isinstance(value, str) and value.strip() in ("", "-"):
        return None
    return value


def normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


class Selector(Record):
    role: Literal["own", "competitor"]
    value: Text = Field(max_length=256)
    lookup: Literal["sku", "model"] = "sku"


class Catalog:
    def __init__(self, grant: Grant, products: dict[str, Product], materials=None, offers=None, retail=None,
                 market_order_offers=None):
        require(grant.own <= products.keys(), "责任清单不完整")
        self.grant = grant
        self.products = products
        self.materials: dict[str, tuple[Material, ...]] = materials or {}
        self.offers: dict[str, tuple[Offer, ...]] = offers or {}
        self.market_order_offers: dict[str, tuple[OfferDetail, ...]] = market_order_offers or {}
        self.retail: dict[str, tuple[Weekly, ...]] = retail or {}
        self.in_pool: dict[str, bool] = {}

    def matching(self, selector: Selector) -> list[str]:
        allowed = self.grant.own if selector.role == "own" else self.grant.competitors
        if selector.lookup == "sku":
            return [selector.value] if selector.value in allowed and selector.value in self.products else []
        return sorted(sku for sku in allowed & self.products.keys()
                      if normalized(self.products[sku].model) == normalized(selector.value))

    def resolve_sku(self, selector: Selector) -> str:
        matches = self.matching(selector)
        require(bool(matches), "当前授权快照中未找到该型号")
        require(len(matches) == 1, "完整型号有歧义，请使用 SKU 编码")
        return matches[0]

    def resolve(self, query: Query) -> tuple[list[str], list[Product]]:
        own = self.grant.own if query.own_skus is None else set(query.own_skus)
        if not own <= self.grant.own:
            raise PermissionError
        require(len(own) <= MAX_OWN, "责任清单过大，请分批指定型号")
        selector = Selector(role="competitor", value=query.competitor, lookup=query.lookup)
        return sorted(own), [self.products[sku] for sku in self.matching(selector)]

    def view(self, sku: str) -> Product:
        if sku not in self.grant.own and sku not in self.grant.competitors:
            raise PermissionError
        product = self.products[sku]
        if self.grant.evidence:
            return product
        return product.model_copy(update={"row_ids": (), "facts": (), "source": None})


def _offer(node, scope):
    data, evidence, key = node["data"], node["evidence"], node["key"]
    kind = node["kind"]
    require(key == [scope.project_id, scope.category_code, evidence["source_table"], evidence["row_id"]]
            and key[2:] == [data["source_table"], data["row_id"]]
            and node["id"] == kind + "-" + canonical_hash(key), "报价来源与节点不符")
    try:
        offer = Offer(evidence_id=node["id"], source=data["source_table"], raw_row_id=str(data["row_id"]),
                      platform=known(data.get("platform")), platform_sku=known(data.get("platform_sku")),
                      shop=known(data.get("shop")), day=data.get("date"), collected_at=data.get("collected_at"),
                      low_hand_price_cny=data.get("low_hand_price_cny"))
    except ValueError:
        return None
    if offer.collected_at.date() != offer.day:
        return None
    try:
        page_price = Decimal(str(data.get("page_price_cny")))
        if not page_price.is_finite() or page_price <= 0 or page_price == 99999:
            page_price = None
    except ArithmeticError:
        page_price = None
    detail = {k: str(data[k]) if known(data.get(k)) is not None else None for k in
              ("goods_id", "hour", "goods_promotion", "shop_discounts", "plat_discounts", "is_in_stock", "link_on_off")}
    return OfferDetail(**offer.model_dump(), page_price_cny=page_price, **detail)


def weekly_fact(node, scope: ProductScope) -> Weekly:
    data, evidence = node["data"], node["evidence"]
    sku, week, channel = data["model_code"], data["period_label"], data["channel"]
    key = [scope.project_id, scope.category_code, sku, week, channel]
    require(node["kind"] == "weekly_retail" and node["key"] == key
            and node["id"] == "weekly_retail-" + canonical_hash(key), "周表节点身份错误")
    row = Weekly(sku=sku, week=week, channel=channel, quantity=known(data["quantity_units"]),
                 amount=known(data["amount_cny"]), source=evidence["table"], evidence_id=node["id"],
                 row_ids=tuple(map(str, evidence.get("row_ids", ()))),
                 content_sha256_counts=evidence.get("content_sha256_counts", {}))
    require(row.row_ids or row.content_sha256_counts, "周表缺少来源行")
    return row


def read_facts(directory: Path, scope: ProductScope, grant: Grant, *,
               supplemental_competitors: frozenset[str] = frozenset(),
               supplemental: dict[str, tuple[Product, tuple[Material, ...]]] | None = None) -> Catalog:
    manifest = json.loads((directory / "manifest.json").read_bytes())
    require(canonical_hash(manifest) == scope.fact_manifest_hash
            and manifest["scope"] == "selling_point_cohort_with_prices" and not manifest["omitted_inputs"]
            and manifest["batch_key"] == scope.snapshot and manifest["category"] == scope.category_code,
            "事实图版本不匹配")
    products, details, links = {}, {}, defaultdict(list)
    requested = grant.own | grant.competitors
    observations = {}
    offers = {"competitor_prices": defaultdict(list), "market_order_prices": defaultdict(list)}
    weekly, retail = {}, defaultdict(list)
    for node in verified_lines(directory / "nodes.jsonl", manifest["output_sha256"]["nodes"]):
        kind = node["kind"]
        if kind == "weekly_retail" and grant.evidence:
            if node["data"]["model_code"] in requested:
                uid = node["id"]
                require(uid not in weekly, "周表节点重复")
                weekly[uid] = weekly_fact(node, scope)
            continue
        if kind in offers and grant.evidence:
            row = node["data"]
            eligible = grant.own if kind == "market_order_prices" else requested
            if row.get("sku") in eligible and row.get("match_status") == "matched":
                offer = _offer(node, scope)
                if offer:
                    require(node["id"] not in observations, "报价节点重复")
                    observations[node["id"]] = kind, row["sku"], row.get("model"), offer
            continue
        if kind not in ("sku", "positioning", "selling_point", "parameter", "audience_text"):
            continue
        data, key, uid = node["data"], node["key"], node["id"]
        sku = data["model_code"]
        require(key[:2] == [scope.project_id, scope.category_code]
                and uid == kind + "-" + canonical_hash(key), "事实节点身份错误")
        if kind == "sku":
            require(key[2:] == [sku] and sku not in products, "型号编码错误或重复")
            brand, ref = data.get("registered_brand") or {}, node["evidence"]
            products[sku] = Product(
                sku=sku, node=uid, model=known(data["model_name"]), brand=known(brand.get("brand_name")),
                sub_brand=known(brand.get("sub_brand_name")), source=ref["table"],
                row_ids=tuple(map(str, ref["row_ids"])),
            )
        elif grant.evidence and sku in requested:
            parameter = kind == "parameter"
            identity = [sku, data["field"]] if parameter else [data["source_table"], data["row_id"], data["slot"]]
            require(key[2:] == identity and uid not in details, "产品证据身份错误或重复")
            details[uid] = (sku, Material(
                kind=kind, evidence_id=uid,
                role=known(data.get("role")), display_rank=data.get("display_rank"), tag=known(data.get("tag")),
                source_time=known(data.get("source_time", node["evidence"].get("source_time"))),
                source=node["evidence"]["table"] if parameter else data["source_table"],
                raw_row_id=sku if parameter else str(data["row_id"]), slot=data.get("slot"),
                label=known(data.get("field" if parameter else "title")),
                value=known(data.get("raw" if parameter else "description")), period=known(data.get("period")),
            ))

    linked = set()
    for edge in verified_lines(directory / "edges.jsonl", manifest["output_sha256"]["edges"]):
        uid = edge["to"]
        if uid in weekly:
            week = weekly[uid]
            require(edge["kind"] == "sku_weekly_retail" and products[week.sku].node == edge["from"]
                    and uid not in linked, "周表证据错配或重复")
            retail[week.sku].append(week)
            linked.add(uid)
        if uid in observations:
            kind, sku, model, offer = observations[uid]
            require(edge["kind"] == "sku_" + kind and products[sku].node == edge["from"]
                    and uid not in linked, "报价指向其他型号或重复")
            if isinstance(model, str) and normalized(model) == normalized(products[sku].model):
                offers[kind][sku].append(offer)
            linked.add(uid)
        if uid in details:
            sku, fact = details[uid]
            require(edge["kind"] == "sku_" + fact.kind and products[sku].node == edge["from"]
                    and uid not in linked, "证据指向其他型号或重复")
            links[sku].append(fact)
            linked.add(uid)
    require(linked == details.keys() | observations.keys() | weekly.keys(), "缺少产品证据关系")
    for sku, facts in links.items():
        old = tuple(Fact(**f.model_dump(include=set(Fact.model_fields))) for f in facts if f.kind != "audience_text")
        products[sku] = products[sku].model_copy(update={"facts": old})
    for sku, (product, claims) in (supplemental or {}).items():
        require((sku in grant.own or sku in grant.competitors & supplemental_competitors)
                and sku not in products and product.sku == sku and claims,
                "厂家补充身份未获授权或与事实图冲突")
        products[sku] = product
        links[sku] = claims
    return Catalog(grant, products, {sku: tuple(facts) for sku, facts in links.items()},
                   {sku: tuple(rows) for sku, rows in offers["competitor_prices"].items()},
                   {sku: tuple(rows) for sku, rows in retail.items()},
                   {sku: tuple(rows) for sku, rows in offers["market_order_prices"].items()})
