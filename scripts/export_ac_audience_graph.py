"""Export reviewed AC audience definitions and their period-specific SKU memberships."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

from ac_audience_review import digest, write_json
from ac_audience_claim_names import ClaimNames, claim_names
from ac_audience_claim_graph import GraphClaimNames, graph_support_names
from ac_audience_slot3 import VERSION as SLOT3_VERSION, write_delta_reports
from ac_audience_support import evaluate_support, read_support_rules, write_additional_candidates, write_support_reports
from audit_ac_dimensions import SLOTS


def page(kind, title, metadata, body):
    meta = {"type": kind, "title": title, "project_id": "catforge-test", "category_code": "AC", **metadata}
    header = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in meta.items())
    return f"---\n{header}\n---\n\n# {title}\n\n{body.strip()}\n"


def cell(value):
    return value.replace("|", "｜").replace("\n", " ").replace("[[", "［［").replace("]]", "］］")


def evidence_reference(row, hit, period, target):
    match = re.fullmatch(r"model_point_comparison:([0-9]+):slot([0-9]+)", hit["evidence_id"])
    if not match or match[1] != str(row["raw_row_id"]):
        raise ValueError(f"Evidence belongs to a different row: {row['sku']}")
    slot = int(match[2])
    if slot not in range(1, 14) or (slot == 3) != target:
        raise ValueError(f"Unexpected evidence slot: {hit['evidence_id']}")
    suffixes = ("标签", "标题", "说明") if target else ("标题", "说明")
    if hit["field"] not in {SLOTS[slot] + suffix for suffix in suffixes}:
        raise ValueError(f"Evidence field does not belong to slot: {hit['field']}")
    if not 0 <= hit["start"] < hit["end"] <= len(hit["original"]) or hit["original"][hit["start"]:hit["end"]] != hit["quote"]:
        raise ValueError(f"Untraceable quote: {hit['evidence_id']}")
    slug = f"sources/ac-claim-{period}-{row['sku'].lower()}-slot{slot}"
    return f"{cell(hit['field'])} · {cell(hit['quote'])} [[{slug}]]"


def export_graph(input_path, claims_path, out, review_ref=None, support_rules=None, segment_rules=None,
                 claim_relations=None, claim_alignment=None, claim_catalog=None, claim_graph=None):
    data = json.loads(input_path.read_text(encoding="utf-8"))
    period = data["period"]
    slot3_only = data["version"] == SLOT3_VERSION
    if (data["project_id"] != "catforge-test" or data["category_code"] != "AC"
            or not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period)
            or data["version"] not in ("ac-single-level-audiences-v1", SLOT3_VERSION)):
        raise ValueError("Expected a single-level AC audience batch for the CatForge test brain")
    if slot3_only and (not support_rules or segment_rules):
        raise ValueError("Slot3 membership export requires separate support rules and no candidate scan")
    segments = {s["code"]: s for s in data["segments"]}
    if (len(segments) != len(data["segments"]) or not segments
            or not all(re.fullmatch(r"AC-SEG-[A-Z0-9-]+", code) for code in segments)):
        raise ValueError("Missing, duplicate or invalid segment code")
    if digest(claims_path) != data["source_sha256"]:
        raise ValueError("Manufacturer source differs from the reviewed snapshot")
    policy = read_support_rules(support_rules, set(segments)) if support_rules else None
    naming_inputs = (claim_catalog, claim_relations, claim_alignment)
    if claim_graph:
        if not slot3_only or not claim_alignment or claim_relations or claim_catalog:
            raise ValueError("Graph reuse requires slot3 memberships, a graph and audience alignment only")
        names = GraphClaimNames(claim_graph, claim_alignment, data)
    else:
        if any(naming_inputs) and (not all(naming_inputs) or not slot3_only):
            raise ValueError("Claim naming requires the catalog, both mappings and slot3-based memberships")
        names = ClaimNames(*naming_inputs, data, policy) if claim_relations else None
    if segment_rules and (not policy or digest(segment_rules) != data["rules_sha256"]):
        raise ValueError("Additional candidates require the matching reviewed audience and support rules")
    support_records = []
    with claims_path.open(encoding="utf-8-sig", newline="") as stream:
        raw_rows = list(csv.DictReader(stream))
    claims = {r["型号编码"]: r for r in raw_rows}
    if len(claims) != len(raw_rows):
        raise ValueError("Duplicate SKU in manufacturer source")
    by_group, primary, by_sku = defaultdict(list), Counter(), {}
    for row in sorted(data["rows"], key=lambda r: r["sku"]):
        sku = row["sku"]
        codes = [hit["code"] for hit in row["memberships"]]
        valid_display = row["display_code"] in codes if codes else slot3_only and row["display_code"] is None
        if (not re.fullmatch(r"AC[0-9]+", sku) or sku in by_sku or not valid_display or
                len(set(codes)) != len(codes) or not set(codes) <= segments.keys()):
            raise ValueError(f"Invalid SKU memberships: {sku}")
        by_sku[sku] = codes
        raw = claims.get(sku)
        if not raw or raw["原表行ID"] != str(row["raw_row_id"]) or raw["期次"] != period:
            raise ValueError(f"Manufacturer row mismatch: {sku}")
        primary[row["display_code"]] += 1
        for hit in row["memberships"]:
            code = hit["code"]
            if hit["label"] != segments[code]["label"]:
                raise ValueError(f"Audience label mismatch: {sku}, {code}")
            for span in ([hit] if slot3_only else [hit, hit["claim_evidence"]]):
                if raw.get(span["field"]) != span["original"]:
                    raise ValueError(f"Manufacturer quote mismatch: {sku}, {span['field']}")
            by_group[code].append((row, hit))
    missing = sorted(sku for sku, codes in by_sku.items() if not codes)
    if (not by_sku or by_sku.keys() != claims.keys() or len(by_sku) != data["sku_count"]
            or len(by_sku) - len(missing) != data["covered_skus"] or missing != sorted(data["uncovered_skus"])
            or (missing and not slot3_only)):
        raise ValueError("Incomplete source SKU coverage")

    index = f"analysis/ac-audiences-{period}"
    source_hash = digest(input_path)
    review = {"review_status": data["review_status"]}
    if review_ref:
        review = {"review_status": "accepted_for_test", "review_ref": review_ref}
    audit = {"period": period, "source_file_sha256": data["source_sha256"],
             "rules_sha256": data["rules_sha256"], "membership_file_sha256": source_hash,
             **review, "evidence_basis": "manufacturer_positioning"}
    if policy:
        audit.update(support_version="ac-audience-promises-v2", support_rules_sha256=digest(support_rules))
    if slot3_only:
        audit.update(membership_version=SLOT3_VERSION, membership_basis="manufacturer_slot3",
                     slot3_sha256=data["slot3_sha256"], baseline_manifest_sha256=data["baseline_manifest_sha256"])
    texts, groups = {}, {}
    for sku, raw in sorted(claims.items()):
        slug = f"sources/ac-claim-{period}-{sku.lower()}-slot3"
        meta = {"period": period, "record_kind": "manufacturer_target_statement",
                "evidence_id": f"model_point_comparison:{raw['原表行ID']}:slot3",
                "source_file_sha256": data["source_sha256"]}
        body = [f"本款 [[sources/ac-sku-{sku.lower()}]]。原表 [[sources/ac-origin-model-point-comparison]]。", ""]
        for field in ("目标人群标签", "目标人群标题", "目标人群说明"):
            body.append(f"- {field} · {cell(raw[field])}")
        texts[slug] = page("source", f"{sku} · {period} · 厂家目标人群原文", meta, "\n".join(body))
    index_body = [f"样本来源 [[sources/ac-batch-{period}]]。每款可以面向多个客群，单次归属用于去重展示。",
                  "", "| 客群 | 适用型号 | 单次归属 |", "|---|---:|---:|"]
    for code, seg in sorted(segments.items()):
        members = by_group[code]
        if (len(members) != seg["sku_count"] or len(members) < data.get("min_skus", 0)
                or primary[code] != seg["display_count"]):
            raise ValueError(f"Segment counts disagree: {code}")
        key = code.removeprefix("AC-SEG-").lower()
        definition = "wiki/concepts/ac-audience-" + key
        snapshot = f"analysis/ac-audience-{period}-{key}"
        label, note = seg["label"], seg["label_note"]
        texts[definition] = page("concept", label, {"record_kind": "audience_definition", "segment_code": code,
                                  "aliases": [note], **review},
                                 f"{note}。\n\n{seg['definition']}\n\n在引用本定义的月度归属页中可以查看适用型号及原文依据。")
        title = f"{period} · 空调 · {label} · 型号归属"
        body = [f"客群定义 [[{definition}]]。本月总表 [[{index}]]。", "",
                f"适用 {len(members)} 款，其中 {primary[code]} 款单次归属在本类。以下记录表达厂家定位推导。",
                "", "| SKU | 品牌与型号 | 单次归属本类 | 厂家目标描述依据 | 本款卖点依据 |",
                "|---|---|---|---|---|"]
        if slot3_only:
            support_slug = f"analysis/ac-audience-support-{period}-{key}"
            body = [f"客群定义 [[{definition}]]。本月总表 [[{index}]]。卖点依据另见 [[{support_slug}]]。", "",
                    f"按厂家目标人群原文归入 {len(members)} 款，其中 {primary[code]} 款在本类单次展示。",
                    "", "| SKU | 品牌与型号 | 单次归属本类 | slot3 归属依据 | 本款卖点关联状态 |",
                    "|---|---|---|---|---|"]
            support_body = [f"对应客群归属 [[{snapshot}]]。每项承诺保留本款主要出处及相同承诺的其他出处。", "",
                            "| SKU | 品牌与型号 | 直接回应的目标诉求及本款卖点 |", "|---|---|---|"]
            if claim_graph:
                linked_topics = {}
                support_body = [f"对应客群归属 [[{snapshot}]]。卖点归类来自 [[{names.audit['claim_graph_index']}]]。"
                                "每条出处列出图谱的全部主题，再列出能回应当前诉求的主题。", "",
                                "| SKU | 品牌与型号 | 客群诉求、卖点主题及出处 |", "|---|---|---|"]
            elif names:
                support_body = [f"对应客群归属 [[{snapshot}]]。使用本期空调通用卖点候选名称，每处引用分别核对。", "",
                                "标记“品类关系待补”的原句可对应已有名称；“通用名称待核对”和“原引用词义不符”保留原话供复核。", "",
                                "| SKU | 品牌与型号 | 目标诉求、通用卖点与本款出处 |", "|---|---|---|"]
        for row, hit in members:
            sku = row["sku"]
            target = evidence_reference(row, hit, period, True)
            claim = "" if slot3_only else evidence_reference(row, hit["claim_evidence"], period, False)
            if policy:
                promises = evaluate_support(claims[sku], policy[code])
                if names:
                    names.annotate(sku, code, promises)
                status = "有直接支撑" if promises else ("厂家已定位，尚未匹配到直接卖点" if slot3_only else "待核实卖点支撑")
                support_records.append({"sku": sku, "brand": row["brand"], "model": row["model"],
                                        "raw_row_id": row["raw_row_id"], "segment_code": code,
                                        "label": label, "status": status, "target_text": hit["original"],
                                        "previous_claim": hit.get("claim_evidence"),
                                        "target": {k: hit[k] for k in ("field", "quote", "start", "end", "evidence_id")},
                                        "promises": promises})
                entries = []
                for promise in promises:
                    if names:
                        cue = cell(promise["target"]["quote"])
                        hits = [promise["primary"], *promise["other_sources"]]
                        refs = []
                        for h in hits:
                            if claim_graph:
                                linked_topics.update({n["slug"]: n for n in h["claim_topics"]})
                                all_names = "、".join(cell(n["topic"]) for n in h["claim_topics"]) or "图谱原槽位待判读"
                                label_text = f"图谱主题「{all_names}」 · 客群回应「{cell(graph_support_names(h))}」"
                            else:
                                label_text = cell(claim_names(h))
                            refs.append(f"{label_text} · {evidence_reference(row, h, period, False)}")
                        entries.append(f"诉求「{cue}」 · " + "<br>".join(refs))
                        continue
                    main = evidence_reference(row, promise["primary"], period, False)
                    others = [f"[[sources/ac-claim-{period}-{sku.lower()}-slot{s['slot']}]]"
                              for s in promise["other_sources"]]
                    cue = cell(promise["target"]["quote"])
                    entries.append(f"{cell(promise['label'])}（目标原词「{cue}」） · {main}"
                                   + (" · 同一承诺另见 " + " ".join(others) if others else ""))
                claim = "<br>".join(entries) if entries else status + "（已检查本款卖点）"
                if slot3_only:
                    if entries:
                        support_body.append(f"| [[sources/ac-sku-{sku.lower()}]] | {cell(row['brand'])} {cell(row['model'])} | {claim} |")
                    claim = status
            selected = "是" if row["display_code"] == code else "否"
            body.append(f"| [[sources/ac-sku-{sku.lower()}]] | {cell(row['brand'])} {cell(row['model'])} | {selected} | {target} | {claim} |")
        texts[snapshot] = page("analysis", title, {**audit, "record_kind": "audience_membership_snapshot",
                               "segment_code": code, "segment_label": label}, "\n".join(body))
        groups[code] = {"definition": definition, "snapshot": snapshot, "label": label,
                        "sku_count": len(members), "display_count": primary[code]}
        if slot3_only:
            groups[code]["support"] = support_slug
            if claim_graph:
                support_body.extend(["", "## 本页引用的通用卖点", ""])
                support_body.extend(f"- {cell(n['family'])}／{cell(n['topic'])} [[{slug}]]"
                                    for slug, n in sorted(linked_topics.items()))
            texts[support_slug] = page("analysis", f"{period} · 空调 · {label} · 本款卖点关联",
                                       {**audit, **(names.audit if names else {}),
                                        "record_kind": "audience_claim_support", "segment_code": code},
                                       "\n".join(support_body))
        index_body.append(f"| {label} [[{snapshot}]] | {len(members)} | {primary[code]} |")
    total = sum(map(len, by_group.values()))
    index_body.append(f"\n去重覆盖 {data['covered_skus']} 款，共 {total} 条型号与客群的适用关系。")
    if policy:
        out.mkdir(parents=True, exist_ok=True)
        support = write_support_reports(out, support_records, {"project_id": data["project_id"],
                                        "category_code": data["category_code"], **audit,
                                        **(names.audit if names else {})}, cohort=by_sku)
        no_support = "条厂家已定位，尚未匹配到直接卖点" if slot3_only else "条待核实"
        index_body.append(f"厂家原文归属中，{support['supported']} 条有直接卖点支撑，"
                          f"{support['needs_review']} {no_support}。相同承诺的多处出处合并展示。")
        if slot3_only:
            write_delta_reports(out, data, support_records)
    texts[index] = page("analysis", f"{period} · 空调目标客群与型号索引",
                        {**audit, "record_kind": "audience_membership_index"}, "\n".join(index_body))
    hashes = {}
    for slug, content in sorted(texts.items()):
        dest = out / "pages" / (slug + ".md")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        hashes[slug] = hashlib.sha256(content.encode()).hexdigest()
    manifest = {**audit, "source_id": "default", "index": index, "segments": groups, "skus": by_sku,
                "sku_count": len(by_sku), "membership_count": total, "pages": hashes}
    if policy:
        manifest["support_summary"] = support
    if names:
        manifest.update(names.audit)
    if segment_rules:
        write_additional_candidates(out, claims, by_sku, policy, segment_rules,
                                    {"project_id": data["project_id"], "category_code": data["category_code"], **audit})
    write_json(out / "manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--claims", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--review-ref", help="Record the existing authorization for admission to the test brain")
    parser.add_argument("--support-rules", type=Path, help="Direct promise rules for the confirmed audience groups")
    parser.add_argument("--segment-rules", type=Path, help="Also scan outside existing memberships for separate review")
    parser.add_argument("--claim-relations", type=Path, help="SKU-slot to canonical category claim relations CSV")
    parser.add_argument("--claim-alignment", type=Path, help="Allowed category topics per audience promise JSON")
    parser.add_argument("--claim-catalog", type=Path, help="Shared category claim vocabulary TSV")
    parser.add_argument("--claim-graph", type=Path, help="Approved claim graph directory containing its manifest and pages")
    args = parser.parse_args()
    result = export_graph(args.input, args.claims, args.out, args.review_ref, args.support_rules, args.segment_rules,
                          args.claim_relations, args.claim_alignment, args.claim_catalog, args.claim_graph)
    print(json.dumps({k: result[k] for k in ("index", "sku_count", "membership_count")}))
