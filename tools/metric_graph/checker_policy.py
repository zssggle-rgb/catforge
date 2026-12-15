"""A frozen name list is a pricing convention, not a claim about store ownership."""
from dataclasses import asdict, dataclass
from datetime import date

from tools.fact_graph.review import hash_of
from .sources import _key, require

JD = "京东商城"
RULE = "rule:checker_price@1"


@dataclass(frozen=True)
class CheckerPolicy:
    version: str
    evidence_id: str
    approved_on: str
    official_names: list[str]
    own_names: list[str]
    review_brands: list[str]

    def __post_init__(self):
        date.fromisoformat(self.approved_on)
        require(_key(self.version) and _key(self.evidence_id), "Missing checker decision")
        for names in (self.official_names, self.own_names, self.review_brands):
            require(isinstance(names, list) and names and all(_key(s) and s.strip() == s for s in names)
                    and len(names) == len(set(names)), "Invalid names in checker policy")
        require(not set(self.official_names).intersection(self.own_names), "Ambiguous shop role")
        require(all("自营" not in s for s in self.official_names), "Self-operated JD store cannot be official")

    def exclude(self, row, item):
        if item and item["own"] is True:
            return "own_sku"
        if row.platform == JD and (row.shop or "").strip() in self.own_names:
            return "own_shop"
        if item and item["own"] is False and item["in_pool"] is False:
            return "outside_pool"
        if item and item["own"] is False and _key(item["brand_name"]) in {_key(b) for b in self.review_brands}:
            return "brand_review"
        return None

    def classify(self, row):
        shop = (row.shop or "").strip()
        if not _key(row.platform) or not _key(shop):
            return "unknown", "missing_shop"
        if row.platform == JD:
            if "自营" in shop:
                return "channel", "jd_self_operated"
            if shop in self.official_names:
                return "official", "provisional_name_match"
        return "channel", "other_channel"

    @property
    def digest(self):
        return hash_of(asdict(self))

    def register(self, graph):
        graph.node(RULE, label="竞品日价归属", version=self.version, approved_on=self.approved_on,
                   evidence_id=self.evidence_id, digest=self.digest, platform=JD, source="checker",
                   match="trimmed_exact_shop_name", official_basis="provisional", own_names=self.own_names,
                   review_brands=self.review_brands, official_count=len(self.official_names),
                   rules=["排除本品机型和已确认的本品店铺，机型与品牌归属冲突单独待核",
                          "仅使用池内、身份一致的非本品，缺平台或店名保留未知",
                          "京东自营计渠道价，京东店名全称命中指定名单暂按竞品官方价",
                          "其余计渠道价，日监测报价不可替代周成交均价"])
        graph.link("source:checker", "classified_by", RULE)
        graph.link(RULE, "checks_ownership", "source:scope")
        for name in self.official_names:
            key = shop_key(name)
            graph.node(key, platform=JD, name=name, role="official", basis="provisional_name_match",
                       evidence_id=self.evidence_id)
            graph.link(RULE, "allows_shop", key)


def shop_key(name):
    return "checker_shop:" + hash_of([JD, name.strip()])
