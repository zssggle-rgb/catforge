"""Reconcile relation content, exact evidence spans, forward edges and backlinks in a test-brain export."""

import argparse
import csv
import json
from pathlib import Path

from ac_claim_parameter_links import read_facts


def edge_set(path, reverse=False):
    with path.open(encoding="utf-8", newline="") as reader:
        return {(b,a) if reverse else (a,b) for a,b in csv.reader(reader,delimiter="\t")}


def verify(batch, source, period, stored, outgoing, incoming):
    manifest = json.loads((batch/"manifest.json").read_text())
    params, claims = read_facts(source, period)
    expected = {(a,b) for a,links in manifest["links"].items() for b in links}
    forward, reverse = edge_set(outgoing), edge_set(incoming,True)
    if expected != forward or expected != reverse:
        raise ValueError(f"Graph mismatch forward (-{len(expected-forward)} +{len(forward-expected)}), "
                         f"backlinks (-{len(expected-reverse)} +{len(reverse-expected)})")
    seen = set()
    checked = 0
    with stored.open(encoding="utf-8") as stream:
        for line in stream:
            entry = json.loads(line)
            slug, body = entry["slug"], entry["body"]
            if slug in seen or slug not in manifest["links"]:
                raise ValueError(f"Unexpected stored page {slug}")
            seen.add(slug)
            md = (batch/"pages"/(slug+".md")).read_text().split("\n---\n",1)[1].strip()
            if body.strip() != md:
                raise ValueError(f"Stored body differs {slug}")
            payload = json.loads(body.split("```json\n",1)[1].split("\n```",1)[0])
            code = entry["model_code"]
            if "parameter_field" in payload:
                if params[code][payload["parameter_field"]] != payload["parameter_raw_value"]:
                    raise ValueError(f"Parameter value differs {slug}")
            for row in payload["relations"]:
                original = claims[code][row["slot"]]
                if original["evidence_id"] != row["evidence_id"]:
                    raise ValueError(f"Evidence identity differs {slug}")
                for e in row["evidence"]:
                    if not original[e["source_part"]].startswith(e["quote"],e["start"]):
                        raise ValueError(f"Quote differs {slug}")
                checked += 1
            for slot, specs in payload.get("spec_sources",{}).items():
                for spec in specs:
                    part = claims[code][int(slot)][spec["source_part"]]
                    if not part.startswith(spec["raw_value"],spec["value_start"]) or not part.startswith(spec["quote"],spec["start"]):
                        raise ValueError(f"Disclosed value differs {slug}")
    if seen != set(manifest["links"]):
        raise ValueError("Stored pages missing")
    return {**manifest["summary"],"verified_pages":len(seen),"verified_relations":checked,
            "outgoing_verified":len(forward),"backlinks_verified":len(reverse)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("batch","source","stored","outgoing","incoming"):
        ap.add_argument("--"+key,type=Path,required=True)
    ap.add_argument("--period",required=True)
    print(json.dumps(verify(**vars(ap.parse_args())),ensure_ascii=False))
