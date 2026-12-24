"""Attach published comparison groups using exact, SKU-local manufacturer passages."""
from collections import defaultdict

from .catalog import require
from .semantic import Definition, Relation


def attach_claims(index, catalog, basis, claims):
    registry = claims["catalogue"]
    children = [child for group in claims["comparisons"].values() for child in group["children"]]
    require(len(children) == len(set(children)) and set(children) == registry.keys(),
            "通用卖点比较分组遗漏或重复")
    for code, group in claims["comparisons"].items():
        quotes = defaultdict(set)
        for child in group["children"]:
            for key, positions in registry[child]["members"].items():
                sku, slot = key.split("/")
                if sku not in index.profiles:
                    continue
                source = claims["slots"][key]
                entries = source["decision"]["claims"]
                passages = basis["profiles"][sku]["passages"]
                for pos in positions:
                    require(type(pos) is int and 0 <= pos < len(entries), "通用卖点原文位置无效")
                    item = passages[slot + "." + entries[pos]["ref"]]
                    require(item["slot"] == slot and item["evidence_id"] == source["evidence_id"]
                            and item["text"].strip(), "通用卖点原文错接")
                    quotes[sku].add((item["evidence_id"], item["text"]))
        require(quotes.keys() == set(group["skus"]) & index.profiles.keys(), "通用卖点成员不符")
        node = "claim/" + code
        definition = Definition(domain="claim", kind="common_selling_point", node=node, code=code,
                                title=group["name"], attributes={"name": group["name"], "口径": claims["confidence"]})
        for sku, lines in quotes.items():
            profile = index.profiles[sku]
            profile.definitions[node] = definition
            profile.relations.append(Relation(
                domain="claim", source=catalog.products[sku].node, target=node, name="具有通用卖点",
                evidence={"source_ids": sorted({eid for eid, _ in lines})}))
            for eid, text in sorted(lines):
                profile.relations.append(Relation(domain="claim", source=eid, target=node,
                                                  name="表达", evidence={"quote": text}))
    for key in claims["slots"]:
        sku, _ = key.split("/")
        if sku in index.profiles:
            index.profiles[sku].covered.add("claim")
    index.versions["claim"] = index.versions["parsed"]
