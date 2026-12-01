"""Extract SKU-level evidence, then consolidate reviewed phrases into offline candidates."""

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


SLOT_FIELDS = ("目标人群标签", "目标人群标题", "目标人群说明")
SCOPE = {"category_code": "AC", "project_id": "catforge-test", "review_status": "pending"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as temp:
        json.dump(data, temp, ensure_ascii=False, indent=2)
        temp.write("\n")
    os.replace(temp.name, path)


def extract(source, lexicon, period):
    """Match source literals independently per role and preserve the original offsets."""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Expected YYYY-MM")
    vocabulary = json.loads(lexicon.read_text(encoding="utf-8"))
    patterns = {}
    for role, terms in vocabulary.items():
        if not terms or any(not isinstance(term, str) or not term for term in terms):
            raise ValueError(f"Empty literal or vocabulary for {role}")
        patterns[role] = re.compile("|".join(re.escape(x) for x in sorted(set(terms), key=lambda x: (-len(x), x))))
    rows = []
    seen_skus, seen_ids = set(), set()
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for record in csv.DictReader(stream):
            sku, row_id = record["型号编码"], record["原表行ID"]
            if record["期次"] != period or not re.fullmatch(r"AC[0-9]+", sku):
                raise ValueError(f"Unexpected period or SKU: {sku!r}")
            if sku in seen_skus or row_id in seen_ids or row_id.strip() in ("", "-"):
                raise ValueError(f"Missing or duplicate source key for {sku}")
            seen_skus.add(sku)
            seen_ids.add(row_id)
            sources = defaultdict(list)
            for field in SLOT_FIELDS:
                raw = record[field]
                if raw.strip() not in ("", "-"):
                    sources[raw].append(field)
            row = {"sku": sku, "brand": record["品牌"], "model": record["型号"], "raw_row_id": row_id,
                   "evidence_id": f"model_point_comparison:{row_id}:slot3", "statements": []}
            row["source_state"] = ("missing" if not sources else
                                   "single_text" if len(sources) == 1 else "multiple_texts")
            for raw, fields in sources.items():
                spans = sorted(({"role": role, "text": m[0], "start": m.start(), "end": m.end()}
                                for role, pattern in patterns.items() for m in pattern.finditer(raw)),
                               key=lambda span: (span["start"], span["end"], span["role"]))
                row["statements"].append({"raw": raw, "fields": fields, "spans": spans})
            rows.append(row)
    if not rows:
        raise ValueError("Empty input batch")
    return {**SCOPE, "stage": "sku_evidence", "period": period, "version": "ac-audience-evidence-v1",
            "source_file_id": digest(source), "lexicon_sha256": digest(lexicon),
            "source": "public.model_point_comparison.slot3", "rows": sorted(rows, key=lambda r: r["sku"])}


def consolidate(extraction_file, taxonomy):
    """Map only observed evidence spans. A SKU counts once per candidate even with several spans."""
    source = json.loads(extraction_file.read_text(encoding="utf-8"))
    if source["stage"] != "sku_evidence" or source["category_code"] != "AC":
        raise ValueError("Expected AC SKU evidence")
    definitions = json.loads(taxonomy.read_text(encoding="utf-8"))
    by_term = defaultdict(list)
    counts = {}
    for group in definitions:
        code = group["code"]
        if code in counts or not code or not group["terms"]:
            raise ValueError(f"Duplicate or empty candidate: {code}")
        counts[code] = Counter()
        for role, terms in group["terms"].items():
            for term in set(terms):
                by_term[role, term].append(code)
    members, unmapped = [], Counter()
    role_counts = defaultdict(Counter)
    for row in source["rows"]:
        hits = defaultdict(list)
        for i, statement in enumerate(row["statements"]):
            for span in statement["spans"]:
                if statement["raw"][span["start"]:span["end"]] != span["text"]:
                    raise ValueError(f"Invalid evidence offset: {row['sku']}")
                key = (span["role"], span["text"])
                if key not in by_term:
                    unmapped[key] += 1
                for code in by_term[key]:
                    hits[code].append({"statement": i, **span})
        for code, evidence in sorted(hits.items()):
            counts[code][row["brand"]] += 1
            role_counts[code].update({item["role"] for item in evidence})
            members.append({"sku": row["sku"], "code": code, "brand": row["brand"],
                            "evidence_id": row["evidence_id"], "source_state": row["source_state"],
                            "evidence": evidence})
    groups = [{**group, "sku_count": sum(counts[group["code"]].values()),
               "sku_count_by_role": dict(role_counts[group["code"]]),
               "brand_counts": dict(counts[group["code"]].most_common())} for group in definitions]
    return {**SCOPE, "stage": "candidate_review", "version": "ac-audience-candidates-v1",
            "period": source["period"], "source_file_id": source["source_file_id"],
            "extraction_sha256": digest(extraction_file), "taxonomy_sha256": digest(taxonomy),
            "sku_count": len(source["rows"]), "groups": groups, "members": members,
            "unmapped": [{"role": k[0], "term": k[1], "mentions": v} for k, v in sorted(unmapped.items())]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    stages = parser.add_subparsers(dest="stage", required=True)
    first = stages.add_parser("extract")
    first.add_argument("--source", type=Path, required=True)
    first.add_argument("--lexicon", type=Path, required=True)
    first.add_argument("--period", required=True)
    second = stages.add_parser("consolidate")
    second.add_argument("--extraction", type=Path, required=True)
    second.add_argument("--taxonomy", type=Path, required=True)
    for command in (first, second):
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.stage == "extract":
        result = extract(args.source, args.lexicon, args.period)
    else:
        result = consolidate(args.extraction, args.taxonomy)
    write_json(args.out, result)


if __name__ == "__main__":
    main()
