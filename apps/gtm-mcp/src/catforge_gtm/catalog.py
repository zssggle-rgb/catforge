"""Authorized SKU lookup on one immutable fact snapshot. No transport dependencies."""

import hashlib
import json
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Digest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Scope(Record):
    instance: Text
    source_id: Text
    project_id: Text
    category_code: Text
    snapshot: Text
    fact_manifest_hash: Digest
    period: Text
    algorithm: Text


class Grant(Record):
    own: frozenset[Text] = Field(min_length=1)
    competitors: frozenset[Text] = Field(min_length=1)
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


class Product(Record):
    sku: Text
    model: Text
    brand: str | None = None
    sub_brand: str | None = None
    node: Text
    source: str | None = None
    row_ids: tuple[str, ...] = ()
    facts: tuple[Fact, ...] = ()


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


class Catalog:
    def __init__(self, grant: Grant, products: dict[str, Product]):
        require(grant.own <= products.keys(), "责任清单不完整")
        self.grant = grant
        self.products = products

    def resolve(self, query: Query) -> tuple[list[str], list[Product]]:
        own = self.grant.own if query.own_skus is None else set(query.own_skus)
        if not own <= self.grant.own:
            raise PermissionError
        require(len(own) <= MAX_OWN, "责任清单过大，请分批指定型号")
        matches = []
        for sku in self.grant.competitors & self.products.keys():
            product = self.products[sku]
            if (sku == query.competitor if query.lookup == "sku"
                    else normalized(product.model) == normalized(query.competitor)):
                matches.append(product)
        return sorted(own), matches

    def view(self, sku: str) -> Product:
        if sku not in self.grant.own and sku not in self.grant.competitors:
            raise PermissionError
        product = self.products[sku]
        if self.grant.evidence:
            return product
        return product.model_copy(update={"row_ids": (), "facts": (), "source": None})


def read_facts(directory: Path, scope: Scope, grant: Grant) -> Catalog:
    manifest = json.loads((directory / "manifest.json").read_bytes())
    require(canonical_hash(manifest) == scope.fact_manifest_hash
            and manifest["scope"] == "selling_point_cohort_with_prices" and not manifest["omitted_inputs"]
            and manifest["batch_key"] == scope.snapshot and manifest["category"] == scope.category_code,
            "事实图版本不匹配")
    products, details, links = {}, {}, defaultdict(list)
    requested = grant.own | grant.competitors
    for node in verified_lines(directory / "nodes.jsonl", manifest["output_sha256"]["nodes"]):
        kind = node["kind"]
        if kind not in ("sku", "positioning", "selling_point", "parameter"):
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
            details[uid] = (sku, Fact(
                kind=kind, evidence_id=uid,
                source=node["evidence"]["table"] if parameter else data["source_table"],
                raw_row_id=sku if parameter else str(data["row_id"]), slot=data.get("slot"),
                label=known(data.get("field" if parameter else "title")),
                value=known(data.get("raw" if parameter else "description")), period=known(data.get("period")),
            ))

    linked = set()
    for edge in verified_lines(directory / "edges.jsonl", manifest["output_sha256"]["edges"]):
        uid = edge["to"]
        if uid in details:
            sku, fact = details[uid]
            require(edge["kind"] == "sku_" + fact.kind and products[sku].node == edge["from"]
                    and uid not in linked, "证据指向其他型号或重复")
            links[sku].append(fact)
            linked.add(uid)
    require(linked == details.keys(), "缺少产品证据关系")
    for sku, facts in links.items():
        products[sku] = products[sku].model_copy(update={"facts": tuple(facts)})
    return Catalog(grant, products)
