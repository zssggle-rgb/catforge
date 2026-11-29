"""Apply a versioned candidate audience dictionary to frozen SKU statements, offline."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from ac_audience_review import digest, write_json


CLAUSE = re.compile(r"[，,。；;！？]|而是|但是")
EXCLUSION = re.compile(r"不适用于?|不适合|不面向|不针对|不属于|并非|不是|不考虑|不关注|不看重|不在意|并不重视|排除")


def normalize(extraction, dictionary):
    batch = json.loads(extraction.read_text(encoding="utf-8"))
    if batch["stage"] != "sku_evidence" or batch["category_code"] != "AC":
        raise ValueError("Expected an AC SKU evidence snapshot")
    groups = json.loads(dictionary.read_text(encoding="utf-8"))
    codes = set()
    entries = []
    for group in groups:
        code = group["code"]
        if not code or code in codes:
            raise ValueError(f"Duplicate or empty code: {code!r}")
        codes.add(code)
        aliases = {}
        for relation, terms in group["terms"].items():
            if relation not in {"等义原词", "含更细限定"}:
                raise ValueError(f"Unsupported membership relation: {relation}")
            for term in terms:
                if not term or term in aliases:
                    raise ValueError(f"Empty or conflicting expression in {code}: {term!r}")
                aliases[term] = relation
        if not aliases:
            raise ValueError(f"No membership expressions for {code}")
        entries.append((code, aliases, group.get("blocked_prefixes", {})))

    rows, counts = [], Counter()
    for sku in batch["rows"]:
        memberships = []
        held = []
        for code, aliases, blocked in entries:
            evidence = []
            for i, statement in enumerate(sku["statements"]):
                raw = statement["raw"]
                for term, relation in aliases.items():
                    start = raw.find(term)
                    while start >= 0:
                        if not any(raw[:start].endswith(prefix) for prefix in blocked.get(term, ())):
                            span = {"statement": i, "start": start, "end": start + len(term),
                                    "quote": term, "relation": relation}
                            clause_prefix = CLAUSE.split(raw[:start])[-1]
                            if EXCLUSION.search(clause_prefix):
                                held.append({"code": code, "reason": "possible_exclusion", **span})
                            else:
                                evidence.append(span)
                        start = raw.find(term, start + len(term))
            if evidence:
                memberships.append({"code": code, "evidence": evidence})
                counts[code] += 1
        rows.append({"sku": sku["sku"], "brand": sku["brand"], "model": sku["model"],
                     "evidence_id": sku["evidence_id"], "source_state": sku["source_state"],
                     "memberships": memberships, "held_for_review": held})
    return {"category_code": "AC", "project_id": batch["project_id"], "period": batch["period"],
            "version": "ac-audience-normalization-v1", "review_status": "pending",
            "source_file_id": batch["source_file_id"], "extraction_sha256": digest(extraction),
            "dictionary_sha256": digest(dictionary), "rows": rows,
            "covered": sum(bool(r["memberships"]) for r in rows),
            "sku_counts": {code: counts[code] for code in sorted(codes)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extraction", type=Path, required=True)
    parser.add_argument("--dictionary", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    write_json(args.out, normalize(args.extraction, args.dictionary))


if __name__ == "__main__":
    main()
