"""Join audience support to the same SKU and source slot in the category claim export."""

import csv
import json
import re
from collections import defaultdict
from dataclasses import dataclass

from ac_audience_review import digest


@dataclass(frozen=True)
class ClaimTopic:
    family_code: str
    family: str
    topic: str


class ClaimNames:
    def __init__(self, catalog, relations, alignment, batch, promise_rules):
        self.by_source = defaultdict(set)
        self.rules = {}
        self.topics = {}
        families, versions = {}, set()
        with catalog.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream, delimiter="\t"):
                code, family, topic = (row[k] for k in ("编码", "卖点大类", "具体卖点"))
                if not all((code, family, topic)) or topic in self.topics or families.setdefault(code, family) != family:
                    raise ValueError("Invalid or ambiguous claim vocabulary")
                self.topics[topic] = ClaimTopic(code, family, topic)
        with relations.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                slot = row["槽位"]
                if ((row["project_id"], row["category_code"], row["期次"], row["source_file_id"]) !=
                    (batch["project_id"], batch["category_code"], batch["period"], "sha256:" + batch["source_sha256"])
                    or not re.fullmatch(r"slot(?:[124-9]|1[0-3])", slot)
                    or row["evidence_id"] != f"model_point_comparison:{row['raw_row_id']}:{slot}"):
                    raise ValueError("Foreign claim snapshot or invalid evidence key")
                versions.add(row["version"])
                key = (row["型号编码"], row["evidence_id"])
                names = self.by_source[key]
                code, family, topic = (row[k] for k in ("大类编码", "卖点大类", "具体卖点"))
                if not any((code, family, topic)):
                    continue
                if self.topics.get(topic) != ClaimTopic(code, family, topic):
                    raise ValueError("Claim relations and vocabulary disagree")
                names.add(topic)
        if len(versions) != 1 or not all(versions):
            raise ValueError("Expected one claim vocabulary version")
        policy = json.loads(alignment.read_text(encoding="utf-8"))
        self.excluded = {(g, c): re.compile(cue, re.I) for g, codes in policy.get("reject_quote", {}).items()
                         for c, cue in codes.items()}
        self.supplements = {k: re.compile(v, re.I) for k, v in policy["quote_supplements"].items()}
        if self.supplements.keys() - self.topics.keys() or any(r.search("") for r in self.supplements.values()):
            raise ValueError("Invalid quote supplement")
        policy = policy["promises"]
        for group, promises in promise_rules.items():
            if set(policy.get(group, {})) != {p.code for p in promises}:
                raise ValueError(f"Missing or unexpected alignment rules for {group}")
            for code, choices in policy[group].items():
                for topic, cue in choices.items():
                    if topic not in self.topics:
                        raise ValueError(f"Unknown claim topic in alignment: {topic}")
                self.rules[group, code] = {topic: re.compile(cue, re.I) if cue else None
                                           for topic, cue in choices.items()}
        if set(policy) != set(promise_rules):
            raise ValueError("Unexpected audience group in alignment")
        if self.excluded.keys() - self.rules.keys() or any(r.search("") for r in self.excluded.values()):
            raise ValueError("Invalid excluded quote rule")
        self.audit = dict(claim_vocabulary_version=versions.pop(), claim_relations_sha256=digest(relations),
                          claim_alignment_sha256=digest(alignment), claim_catalog_sha256=digest(catalog),
                          claim_vocabulary_status="candidate")

    def annotate(self, sku, group, promises):
        for promise in promises:
            for hit in [promise["primary"], *promise["other_sources"]]:
                key = (sku, hit["evidence_id"])
                if key not in self.by_source:
                    raise ValueError(f"Missing source slot in claim export: {key}")
                exclude = self.excluded.get((group, promise["code"]))
                if exclude and exclude.search(hit["quote"]):
                    hit["claim_topics"] = []
                    hit["claim_name_status"] = "原引用词义不符"
                    continue
                topics = []
                for topic, cue in self.rules[group, promise["code"]].items():
                    if cue and not cue.search(hit["quote"]):
                        continue
                    if topic in self.by_source[key]:
                        basis = "同槽已归类"
                    elif topic in self.supplements and self.supplements[topic].search(hit["quote"]):
                        basis = "原句可归，品类关系待补"
                    else:
                        continue
                    name = self.topics[topic]
                    topics.append(dict(code=name.family_code, family=name.family, topic=name.topic, basis=basis))
                hit["claim_topics"] = topics


def claim_names(hit):
    if "support_topic_codes" in hit:
        return "、".join(f"{n['family']}／{n['topic']}" for n in hit["claim_topics"]) or "图谱原槽位待判读"
    return "、".join(f"{n['family']}／{n['topic']}" +
                    ("（品类关系待补）" if n["basis"] != "同槽已归类" else "")
                    for n in hit["claim_topics"]) or hit.get("claim_name_status", "通用名称待核对")


def naming_status(hits):
    if hits and "support_topic_codes" in hits[0]:
        return "图谱已有名称" if any(h["claim_topics"] for h in hits) else "图谱原槽位待判读"
    topics = [topic for hit in hits for topic in hit["claim_topics"]]
    if any(topic["basis"] == "同槽已归类" for topic in topics):
        return "同槽已归类"
    if topics:
        return "原句可归，品类关系待补"
    if hits and all(hit.get("claim_name_status") == "原引用词义不符" for hit in hits):
        return "原引用词义不符"
    return "通用名称待核对"
