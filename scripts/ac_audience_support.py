"""Match a specific manufacturer promise to a stated need within one SKU."""

import csv
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ac_audience_review import SLOT_FIELDS, write_json
from ac_audience_claim_names import claim_names, naming_status
from ac_audience_claim_graph import graph_support_names, graph_support_status
from audit_ac_dimensions import SLOTS, profile_evidence, read_profile_rules


CLAUSES = re.compile(r"[^，,。；;！？!?\n]+")
NEGATIVE = re.compile(r"(?:并不|不再|不支持|不提供|不具备|不适用|未配备|无法|不适合|无需|无须|告别|解决不了|没有)[^，,。；;、]{0,10}$|(?:无|非)$")
NUMBER = re.compile(r"\d+(?:\.\d+)?\s*(?:%|米|㎡|m²|m³|分贝|dB|年|秒|分钟|度电|kWh|℃)", re.I)


@dataclass(frozen=True)
class PromiseRule:
    code: str
    label: str
    target: re.Pattern
    claim: re.Pattern
    exclude: re.Pattern | None
    specific: re.Pattern | None
    exclude_title: re.Pattern | None
    basis: re.Pattern | None
    fallback: bool


def read_support_rules(path: Path, segments: set[str]) -> dict[str, list[PromiseRule]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if set(raw) != segments:
        raise ValueError("Support rule groups and reviewed audience groups differ")
    result = {}
    for group, entries in raw.items():
        rules = []
        for entry in entries:
            if not entry["code"] or not entry["label"] or any(r.code == entry["code"] for r in rules):
                raise ValueError(f"Invalid or duplicate promise in {group}")
            def pattern(key):
                value = re.compile(entry[key], re.I)
                if value.search(""):
                    raise ValueError(f"Empty {key} match in {group}")
                return value
            rules.append(PromiseRule(entry["code"], entry["label"], pattern("target"), pattern("claim"),
                                     pattern("exclude") if entry.get("exclude") else None,
                                     pattern("specific") if entry.get("specific") else None,
                                     pattern("exclude_title") if entry.get("exclude_title") else None,
                                     pattern("basis") if entry.get("basis") else None,
                                     entry.get("fallback", False)))
        if not rules:
            raise ValueError(f"Missing promise rules for {group}")
        result[group] = rules
    return result


def _evidence(row, slot, field, original, offset, text):
    return {"slot": slot, "field": field, "original": original, "start": offset, "end": offset + len(text),
            "quote": text, "evidence_id": f"model_point_comparison:{row['原表行ID']}:slot{slot}"}


def _positive(pattern, text):
    return next((m for m in pattern.finditer(text) if not NEGATIVE.search(text[:m.start()])), None)


def _segments_of_text(text):
    for match in CLAUSES.finditer(text):
        value = match[0].strip()
        if value and value not in ("-", "—"):
            yield match.start() + len(match[0]) - len(match[0].lstrip()), value


def evaluate_support(raw: dict, rules: list[PromiseRule]) -> list[dict]:
    target_fields = [(field, raw[field]) for field in SLOT_FIELDS]
    source_texts = {text.strip() for _, text in target_fields}
    promises = []
    fallbacks = []
    for rule in rules:
        cue = None
        for field, original in target_fields:
            match = _positive(rule.target, original)
            if match:
                cue = _evidence(raw, 3, field, original, match.start(), match[0])
                break
        if cue is None:
            continue
        sources = []
        for slot, prefix in SLOTS.items():
            if slot == 3:
                continue
            title = raw.get(prefix + "标题", "")
            if rule.exclude_title and rule.exclude_title.search(title):
                continue
            title_match = _positive(rule.claim, title)
            grounded = rule.basis is None or bool(_positive(rule.basis, title + "。" + raw.get(prefix + "说明", "")))
            candidates = []
            for suffix in ("标题", "说明"):
                field = prefix + suffix
                original = raw.get(field, "")
                for offset, clause in _segments_of_text(original):
                    if clause in source_texts or original.strip() in source_texts:
                        continue
                    match = _positive(rule.claim, clause)
                    if not match or (rule.exclude and rule.exclude.search(clause)):
                        continue
                    specific = bool(rule.specific and rule.specific.search(clause))
                    detail = slot >= 4
                    rank = (grounded, bool(specific), bool(title_match), bool(NUMBER.search(clause)), detail,
                            suffix == "说明", len(match[0]), -slot, -offset)
                    candidates.append((rank, _evidence(raw, slot, field, original, offset, clause)))
            if candidates:
                sources.append(max(candidates, key=lambda item: item[0]))
        if any(rank[0] for rank, _ in sources):
            sources.sort(key=lambda item: item[0], reverse=True)
            bucket = fallbacks if rule.fallback else promises
            bucket.append({"code": rule.code, "label": rule.label, "target": cue,
                           "primary": sources[0][1], "other_sources": [s for _, s in sources[1:]]})
    return promises or fallbacks


def write_support_reports(out: Path, records: list[dict], audit: dict, cohort=None):
    counts = Counter(len(row["promises"]) for row in records)
    all_skus = set(cohort) if cohort is not None else {row["sku"] for row in records}
    supported_skus = {row["sku"] for row in records if row["promises"]}
    summary = {"sku": len(all_skus), "memberships": len(records),
               "supported_sku": len(supported_skus), "review_only_sku": sorted(all_skus - supported_skus),
               "supported": len(records) - counts[0], "needs_review": counts[0],
               "promises": sum(size * count for size, count in counts.items()),
               "other_sources": sum(len(p["other_sources"]) for r in records for p in r["promises"]),
               "distribution": dict(sorted(counts.items()))}
    named = "claim_vocabulary_version" in audit
    graph = "claim_graph_manifest_sha256" in audit
    if named:
        promises = [p for r in records for p in r["promises"]]
        sources = [[p["primary"], *p["other_sources"]] for p in promises]
        summary["named_promises"] = dict(Counter(naming_status(hits) for hits in sources))
        summary["named_sources"] = dict(Counter(naming_status([h]) for hits in sources for h in hits))
        if graph:
            summary["audience_support_by_promise"] = dict(Counter(graph_support_status(hits) for hits in sources))
    write_json(out / "support.json", {**audit, "summary": summary, "rows": records})
    with (out / "逐款客群与卖点.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        historical = [] if audit.get("membership_basis") == "manufacturer_slot3" else ["旧版代表卖点（供复核）"]
        columns = ["通用卖点（主要出处）", "本项对齐结果（全部出处）", "原承诺说明"] if named else ["直接回应的承诺"]
        if graph:
            columns = ["图谱已有大类与主题（主要出处）", "图谱归类（全部出处）", "回应诉求的主题（主要出处）",
                       "客群支撑判断（全部出处）", "原承诺说明"]
        writer.writerow(["SKU", "品牌", "型号", "目标客群", "slot3厂家原文", "原卖点关联状态" if named else "状态", *columns,
                         "承诺对应的目标短语", "主要出处", "卖点原句片段", "相同承诺其他出处", "原表行ID", *historical])
        for row in records:
            head = [row[k] for k in ("sku", "brand", "model", "label", "target_text", "status")]
            previous = [row["previous_claim"]["original"]] if historical else []
            if not row["promises"]:
                writer.writerow([*head, *([""] * len(columns)), "", "", "", "", row["raw_row_id"], *previous])
            for p in row["promises"]:
                main = p["primary"]
                others = " | ".join(f"slot{s['slot']} {claim_names(s) + ' · ' if named else ''}{s['quote']}"
                                    for s in p["other_sources"])
                labels = ([claim_names(main), naming_status([main, *p["other_sources"]]), p["label"]]
                          if named else [p["label"]])
                if graph:
                    hits = [main, *p["other_sources"]]
                    labels = [claim_names(main), naming_status(hits), graph_support_names(main),
                              graph_support_status(hits), p["label"]]
                    others = " | ".join(f"slot{h['slot']} {claim_names(h)} · 客群回应「{graph_support_names(h)}」 · {h['quote']}"
                                        for h in p["other_sources"])
                writer.writerow([*head, *labels, p["target"]["quote"], f"slot{main['slot']}",
                                 main["quote"], others, row["raw_row_id"], *previous])
    lines = ["# 空调目标客群卖点复核", "", f"期次 {audit['period']}。逐一核对 {summary['sku']} 款、"
             f"{len(records)} 条客群归属。{len(supported_skus)} 款至少有一项直接承诺，"
             f"{len(all_skus - supported_skus)} 款尚未匹配到直接卖点。", "",
             "| 客群 | 客群归属 | 有直接支撑 | 尚未匹配 | 独立承诺数 |", "|---|---:|---:|---:|---:|"]
    for label in dict.fromkeys(r["label"] for r in records):
        members = [r for r in records if r["label"] == label]
        supported = sum(bool(r["promises"]) for r in members)
        lines.append(f"| {label} | {len(members)} | {supported} | {len(members) - supported} | "
                     f"{sum(len(r['promises']) for r in members)} |")
    lines.extend(["", f"直接承诺合计 {summary['promises']} 项，每项选一处主要出处。"
                  f"另有 {summary['other_sources']} 处引用支持相同承诺。", "",
                  "状态表示本次厂家定位规则的结果。原文点名的客群保留；直接支撑要求本款卖点回应原文中的条件或关注点。"
                  "待核实包含厂家未给出直接依据和现有规则未能识别的表达。各客群覆盖可重叠。"])
    if graph:
        lines.insert(2, "以下直接支撑数沿用原承诺规则。本轮按图谱主题复核的支撑结果见文末。\n")
        lines.extend(["", "## 卖点图谱归类", "", "| 图谱状态 | 原承诺项数 | 出处引用数 |", "|---|---:|---:|"])
        for state in ("图谱已有名称", "图谱原槽位待判读"):
            lines.append(f"| {state} | {summary['named_promises'].get(state, 0)} | {summary['named_sources'].get(state, 0)} |")
        lines.extend(["", "## 卖点对本款客群的支撑", "", "| 客群支撑判断 | 原承诺项数 |", "|---|---:|"])
        lines.extend(f"| {k} | {v} |" for k, v in sorted(summary["audience_support_by_promise"].items()))
    elif named:
        lines.extend(["", "## 当期通用卖点名称对齐", "",
                      "每项旧承诺按其全部出处统计一次。优先计入有同槽品类关系的结果，然后计入有明确原句的待补关系。"
                      "全部出处均词义不符时单列。出处列按每次引用独立统计。", "",
                      "| 对齐结果 | 原承诺项数 | 出处引用数 |", "|---|---:|---:|"])
        for status in ("同槽已归类", "原句可归，品类关系待补", "通用名称待核对", "原引用词义不符"):
            lines.append(f"| {status} | {summary['named_promises'].get(status, 0)} | "
                         f"{summary['named_sources'].get(status, 0)} |")
    (out / "复核统计.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def write_additional_candidates(out, claims, memberships, policy, segment_rules, audit):
    """Check combinations outside the reviewed memberships, keeping them separate from the graph."""
    definitions = {r["code"]: r for r in read_profile_rules(segment_rules)}
    if not policy.keys() <= definitions.keys():
        raise ValueError("Missing audience definition for the additional-candidate scan")
    rows = []
    for sku, known in sorted(memberships.items()):
        raw = claims[sku]
        targets = [(3, field, raw[field]) for field in SLOT_FIELDS]
        for code in sorted(policy.keys() - set(known)):
            definition = definitions[code]
            cues = [profile_evidence(targets, pair["target"], raw["原表行ID"]) for pair in definition["pairs"]]
            cue = next((c for c in cues if c), None)
            if cue is None:
                continue
            promises = evaluate_support(raw, policy[code])
            if promises:
                rows.append({"sku": sku, "brand": raw["品牌"], "model": raw["型号"], "raw_row_id": raw["原表行ID"],
                             "segment_code": code, "label": definition["label"], "target": cue, "promises": promises})
    checked = sum(len(policy) - len(codes) for codes in memberships.values())
    write_json(out / "归属外候选.json", {**audit, "review_status": "pending", "checked_pairs": checked, "rows": rows})
    lines = ["# 归属外候选", "", f"另核对 {checked} 个现行名单以外的型号与客群组合，发现 {len(rows)} 条候选。",
             "候选需核实人群具体关注点，独立于已审阅的型号归属。", "",
             "| 品牌与型号 | 候选客群 | 厂家目标人群原文 | 本款卖点 |", "|---|---|---|---|"]
    for row in rows:
        examples = " / ".join(f"slot{p['primary']['slot']} · {p['primary']['quote']}" for p in row["promises"])
        values = [row["brand"] + " " + row["model"], row["label"], row["target"]["original"], examples]
        lines.append("| " + " | ".join(s.replace("|", "｜").replace("\n", " ") for s in values) + " |")
    (out / "归属外候选.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
