"""Build evidence-backed SKU links from a reviewed working or owner-approved vocabulary."""
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from graph_material import FIELDS, clean, records, save_batch, sha, write_lines


DIMENSIONS = ("sellpoint", "audience", "scene", "task", "concern", "battlefield")
ROLE = {"sellpoint": {"claim"}, "audience": {"positioning"},
        "scene": {"positioning", "claim"}, "task": {"positioning", "claim"},
        "concern": {"positioning", "claim"}}
SCOPE = ("project_id", "category_code", "period")


def load(path):
    return json.loads(path.read_text())


def verified(folder):
    manifest = load(folder / "manifest.json")
    for name, value in manifest["files"].items():
        if Path(name).name != name or sha(folder / name) != value:
            raise ValueError(f"批次内容与清单不一致 {name}")
    return manifest


def citation(ref, evidence, sku=None):
    row = evidence[ref["evidence_id"]]
    field, quote = ref["field"], clean(ref["quote"])
    original = row["fields"].get(field, "")
    if not quote or quote not in original or (sku and row["sku"] != sku):
        raise ValueError("引文不能定位到本款原文")
    return {**ref, "sku": row["sku"], "start": original.index(quote)}


def examine(catalog, material):
    manifest = verified(material)
    if any(catalog[k] != manifest[k] for k in SCOPE):
        raise ValueError("词典与事实快照范围不符")
    dim, items = catalog["dimension"], catalog["items"]
    if dim not in DIMENSIONS or not isinstance(items, list) or len(items) > 20:
        raise ValueError("每个维度最多 20 个通用项")
    examples = {r["evidence_id"]: r for r in records(material / "evidence.jsonl")}
    codes, names = set(), set()
    for item in items:
        code, name = item["code"], clean(item["name"])
        if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", code) or not name
                or code in codes or name in names or name in {"其他", "综合", "通用", "未知"}
                or any(not clean(item[k]) for k in ("definition", "exclude"))):
            raise ValueError(f"编码、名称、定义或排除边界有误 {code}")
        codes.add(code)
        names.add(name)
        if not item["examples"]:
            raise ValueError(f"缺少可回查的型号原句 {name}")
        for ref in item["examples"]:
            citation(ref, examples)
            if dim in ROLE and examples[ref["evidence_id"]]["role"] not in ROLE[dim]:
                raise ValueError(f"正例来源角色与维度不符 {code}")
        # Alternative expressions are separate rules. All required terms must occur in ONE field.
        for rule in item.get("rules", []):
            if (dim not in ROLE or rule["role"] not in ROLE[dim] or rule["field"] not in FIELDS
                    or not rule["all"] or not all(isinstance(t, str) and clean(t) for t in rule["all"])
                    or any(not clean(t) for t in rule.get("exclude", []))):
                raise ValueError(f"归类规则无效 {code}")
    return manifest, examples


def review(catalog_path, material, out):
    catalog = load(catalog_path)
    manifest, evidence = examine(catalog, material)
    dim = catalog["dimension"]
    def generate(stage):
        (stage / "catalog.json").write_bytes(catalog_path.read_bytes())
        rows = []
        for item in catalog["items"]:
            rows.append({"code": item["code"], "name": item["name"], "definition": item["definition"],
                         "exclude": item["exclude"], "examples": [citation(v,evidence) for v in item["examples"]]})
        write_lines(stage / "cards.jsonl", rows)
        return {**{k: manifest[k] for k in SCOPE}, "version": catalog["version"], "dimension": dim,
                "review_status": "awaiting_owner_review", "item_count": len(rows),
                "catalog_sha256": sha(catalog_path), "material_sha256": sha(material / "manifest.json")}
    return save_batch(out, generate)


def link(review_dir, material, approval_path, out):
    rc, approval = verified(review_dir), load(approval_path)
    catalog_path = review_dir / "catalog.json"
    catalog = load(catalog_path)
    manifest, evidence = examine(catalog, material)
    dim = catalog["dimension"]
    working = approval.get("decision") == "working_review"
    reviewer, reference = ("reviewed_by", "review_ref") if working else ("confirmed_by", "confirmation_ref")
    if (approval.get("decision") not in {"approved", "working_review"} or not clean(approval.get(reviewer))
            or not clean(approval.get(reference))
            or any(approval.get(k) != rc[k] for k in (*SCOPE,"dimension","catalog_sha256","material_sha256"))
            or sha(material / "manifest.json") != rc["material_sha256"]
            or sha(catalog_path) != rc["catalog_sha256"]):
        raise ValueError("缺少与本期词典和事实绑定的工作复核或负责人确认记录")
    if dim == "battlefield":
        raise ValueError("战场须使用已审画像、逐款上游节点、渠道和规格入场；请使用品类战场匹配器")
    mappings, inverse, unmatched = [], defaultdict(set), []
    roster = {r["sku"] for r in records(material / "sku_facts.jsonl")}
    covered = set()
    approved_examples = {(ref["evidence_id"], item["code"]): ref
                         for item in catalog["items"] for ref in item["examples"]}
    for row in evidence.values():
        if row["role"] not in ROLE[dim]:
            continue
        matched = False
        for item in catalog["items"]:
            ref = approved_examples.get((row["evidence_id"], item["code"]))
            hits = []
            if ref:
                hits.append((ref["field"], ref["quote"], [ref["quote"]], "catalog_example"))
            for rule in item.get("rules", []):
                text = row["fields"].get(rule["field"], "")
                if (row["role"] != rule["role"] or not all(t in text for t in rule["all"])
                        or any(t in text for t in rule.get("exclude", []))):
                    continue
                hits.append((rule["field"], text, rule["all"], "source_rule_match"))
                break
            if hits:
                field, quote, terms, basis = hits[0]
                covered.add(row["sku"])
                matched = True
                inverse[item["code"]].add(row["sku"])
                mappings.append({"sku": row["sku"], "item_code": item["code"], "name": item["name"],
                    "evidence_id": row["evidence_id"], "raw_row_id": row["raw_row_id"],
                    "slot": row["slot"], "field": field, "quote": quote,
                    "matched_terms": terms, "confidence": basis,
                    "review_status": "candidate_link"})
        if not matched:
            unmatched.append({"sku": row["sku"], "evidence_id": row["evidence_id"], "reason": "待判原文"})
    def generate(stage):
        write_lines(stage / "sku_item_evidence.jsonl", mappings)
        write_lines(stage / "unmatched.jsonl", unmatched)
        (stage / "item_skus.json").write_text(json.dumps({item["code"]: sorted(inverse[item["code"]])
            for item in catalog["items"] if inverse.get(item["code"])}, ensure_ascii=False, indent=2))
        (stage / "uncovered_skus.json").write_text(json.dumps(sorted(roster-covered), ensure_ascii=False))
        return {**{k: manifest[k] for k in SCOPE}, "version": catalog["version"], "dimension": dim,
                "review_status": "working_candidate_links" if working else "candidate_links",
                "catalog_sha256": sha(catalog_path),
                "material_sha256": rc["material_sha256"], "approval_sha256": sha(approval_path),
                "skus": len(roster), "covered_skus": len(covered), "evidence_links": len(mappings),
                "sku_item_pairs": sum(map(len, inverse.values())), "unmatched_statements": len(unmatched)}
    return save_batch(out, generate)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="action", required=True)
    for mode, extra in (("review", ("catalog",)), ("link", ("review-dir","approval"))):
        sub = commands.add_parser(mode)
        for key in ("material","out",*extra):
            sub.add_argument("--" + key, required=True, type=Path)
    args = p.parse_args()
    try:
        result = (review(args.catalog, args.material, args.out) if args.action == "review" else
                  link(args.review_dir, args.material, args.approval, args.out))
    except (ValueError, KeyError, OSError) as exc:
        p.exit(1, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
