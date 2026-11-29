"""Read the approved claim definitions and SKU-slot assignments from their graph snapshot."""

from collections import defaultdict
import json
import re

from ac_audience_review import digest


def read_claim_graph(root, batch):
    manifest = root / "manifest.json"
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    if (any(meta[k] != batch[k] for k in ("project_id", "category_code", "period", "source_sha256"))
            or not meta["review_ref"] or not meta["reviewed_evidence_sha256"]):
        raise ValueError("Claim graph and audience source differ")
    families, topics = {}, {}
    sources = defaultdict(set)
    pending = set()
    period = re.escape(batch["period"])
    source = re.compile(r"\[\[sources/ac-claim-" + period + r"-(ac\d+)-slot([0-9]+)\]\](?: ·)? "
                        r"(model_point_comparison:\d+:slot([0-9]+))")
    for slug, expected in meta["pages"].items():
        if not re.fullmatch(r"(?:analysis|wiki/concepts)/ac-claim-[a-z0-9-]+", slug):
            raise ValueError(f"Invalid claim page slug: {slug}")
        path = root / "pages" / (slug + ".md")
        if digest(path) != expected:
            raise ValueError(f"Claim graph page hash differs: {slug}")
        _, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
        attrs = {k: json.loads(v) for k, v in (line.split(": ", 1) for line in header.strip().splitlines())}
        kind = attrs["record_kind"]
        if kind in ("claim_topic_definition", "claim_family_definition"):
            if attrs["review_status"] != "approved":
                raise ValueError("Expected approved claim definition")
            if kind == "claim_family_definition":
                families[attrs["family_code"]] = attrs["title"]
            else:
                topics[attrs["topic_code"]] = dict(code=attrs["family_code"], topic=attrs["title"], slug=slug)
        if kind in ("claim_topic_evidence", "claim_pending_evidence"):
            status = "pending" if kind == "claim_pending_evidence" else "approved_snapshot"
            if (attrs["period"] != batch["period"] or attrs["source_sha256"] != meta["source_sha256"]
                    or attrs["review_status"] != status):
                raise ValueError("Foreign claim evidence page")
            for line in body.splitlines():
                if not line.startswith("- [[sources/"):
                    continue
                match = source.search(line)
                if not match or match[2] != match[4] or int(match[2]) not in (1, 2, *range(4, 14)):
                    raise ValueError(f"Invalid source reference: {slug}")
                key = (match[1].upper(), match[3])
                if kind == "claim_pending_evidence":
                    pending.add(key)
                else:
                    sources[key].add(attrs["topic_code"])
    counts = meta["counts"]
    if (set(sources) & pending or len(sources) + len(pending) != counts["slots"] or
            len(pending) != counts["pending_slots"] or len(topics) != counts["topics"] or
            len(families) != counts["families"] or sum(map(len, sources.values())) != counts["topic_slots"]):
        raise ValueError("Claim graph counts differ from manifest")
    for code, topic in topics.items():
        topic.update(family=families[topic["code"]], topic_code=code)
    by_source = {key: [topics[c] for c in sorted(codes)] for key, codes in sources.items()}
    by_source.update({key: [] for key in pending})
    audit = dict(claim_graph_manifest_sha256=digest(manifest), claim_vocabulary_version=meta["version"],
                 claim_graph_evidence_sha256=meta["reviewed_evidence_sha256"], claim_vocabulary_status="approved",
                 claim_graph_index=meta["index"])
    return by_source, audit


class GraphClaimNames:
    def __init__(self, root, alignment, batch):
        self.by_source, self.audit = read_claim_graph(root, batch)
        self.audit["claim_alignment_sha256"] = digest(alignment)
        policy = json.loads(alignment.read_text(encoding="utf-8"))
        self.eligible = {(g, code): {topic: re.compile(cue, re.I) if cue else None for topic, cue in choices.items()}
                         for g, rules in policy["promises"].items() for code, choices in rules.items()}
        self.reject = {(g, code): re.compile(cue, re.I) for g, rules in policy.get("reject_quote", {}).items()
                       for code, cue in rules.items()}

    def annotate(self, sku, group, promises):
        for promise in promises:
            key = (group, promise["code"])
            eligible = self.eligible.get(key, {})
            reject = self.reject.get(key)
            for hit in [promise["primary"], *promise["other_sources"]]:
                source = (sku, hit["evidence_id"])
                if source not in self.by_source:
                    raise ValueError(f"Absent source in approved claim graph: {source}")
                hit["claim_topics"] = self.by_source[source]
                excluded = reject and reject.search(hit["quote"])
                hit["support_topic_codes"] = [
                    n["topic_code"] for n in hit["claim_topics"] if not excluded and n["topic"] in eligible
                    and (not eligible[n["topic"]] or eligible[n["topic"]].search(hit["quote"]))]
                hit["audience_support_status"] = "匹配客群诉求" if hit["support_topic_codes"] else "客群支撑待核对"
                if excluded:
                    hit["audience_support_status"] = "原引用词义不符"


def graph_support_status(hits):
    if any(h["support_topic_codes"] for h in hits):
        return "匹配客群诉求"
    if hits and all(h["audience_support_status"] == "原引用词义不符" for h in hits):
        return "原引用词义不符"
    return "客群支撑待核对"


def graph_support_names(hit):
    return "、".join(n["topic"] for n in hit["claim_topics"] if n["topic_code"] in hit["support_topic_codes"]
                    ) or hit["audience_support_status"]
