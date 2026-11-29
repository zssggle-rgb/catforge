"""Reproduce a reviewed AC selling-point dimension and stage verifiable GBrain pages."""

import argparse
import csv
import hashlib
import html
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


ASSETS = Path(__file__).with_name("ac_claim_families")
SLOTS = {1: "核心定位", 2: "差异化定位", **{n: f"商详TOP{n-3}" for n in range(4, 9)},
         **{n: f"其余卖点槽位{n}" for n in range(9, 14)}}
CLAUSE = re.compile(r"[^，,。；;！？!?\n]+")
DENIED = re.compile(r"(?:不支持|不具备|未提供|无法实现|没有|未配备)[^，。；、]{0,7}$")
MISSING = {"", "-", "—", "/", "暂无", "无", "null"}
PAGE_MODELS = 35


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Rule:
    family: str
    name: str
    topic: str
    label: str
    match: re.Pattern


@dataclass(frozen=True)
class Slot:
    sku: str
    brand: str
    model: str
    row: str
    number: int

    @property
    def key(self):
        return f"model_point_comparison:{self.row}:slot{self.number}"

    def link(self, period):
        return f"sources/ac-claim-{period}-{self.sku.lower()}-slot{self.number}"

    @property
    def identity(self):
        return "sources/ac-sku-" + self.sku.lower()


@dataclass(frozen=True)
class Hit:
    source: Slot
    rule: Rule
    field: str
    quote: str
    word: str


def _rules(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rules = [Rule(x["编码"], x["卖点大类"], x["主题编码"], x["具体卖点"], re.compile(x["证据表达式"], re.I))
                 for x in csv.DictReader(stream, delimiter="\t")]
    names = {(r.family, r.name) for r in rules}
    if (not rules or len(names) != len({r.family for r in rules}) or len({r.topic for r in rules}) != len(rules)
            or len({(r.family, r.label) for r in rules}) != len(rules)
            or any(not re.fullmatch("[a-z][a-z0-9-]*", code) for r in rules for code in (r.family, r.topic))
            or any(not r.name or not r.label or r.match.search("") for r in rules)):
        raise ValueError("Invalid or ambiguous family/topic rule")
    return rules


def _first_hit(rule, fields):
    for field, value in fields:
        for clause in CLAUSE.finditer(value):
            quote = clause[0].strip()
            for match in rule.match.finditer(quote):
                if not DENIED.search(quote[:match.start()]):
                    return field, quote, match[0]
    return None


def _classify(source, period, rules):
    skus, row_ids, slots, hits, pending = set(), set(), [], [], []
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            sku, raw_id = row["型号编码"], row["原表行ID"]
            if (row["期次"] != period or not re.fullmatch(r"AC\d+", sku) or not raw_id.isdigit()
                    or sku in skus or raw_id in row_ids):
                raise ValueError("Wrong period or invalid/duplicate SKU or source row")
            skus.add(sku)
            row_ids.add(raw_id)
            for n, prefix in SLOTS.items():
                keys = ("标题", "说明", "标签") if n >= 9 else ("标题", "说明")
                fields = [(k, row[prefix+k].strip()) for k in keys if row[prefix+k].strip().lower() not in MISSING]
                if not fields:
                    continue
                slot = Slot(sku, row["品牌"], row["型号"], raw_id, n)
                slots.append(slot)
                matched = [Hit(slot, rule, *hit) for rule in rules if (hit := _first_hit(rule, fields))]
                if matched:
                    hits.extend(matched)
                else:
                    pending.append(slot)
    if not skus or len(skus) != len({s.sku for s in slots}):
        raise ValueError("Empty batch or SKU without any claim slot")
    return slots, hits, pending


def _evidence_digest(hits, pending):
    rows = [[h.source.sku, h.source.row, f"slot{h.source.number}", h.rule.family, h.rule.label,
             h.field, h.quote, h.word] for h in hits]
    rows.extend([s.sku, s.row, f"slot{s.number}", "", "", "", "", ""] for s in pending)
    return _sha(json.dumps(sorted(rows), ensure_ascii=False, separators=(",", ":")).encode())


def _literal(text):
    return html.escape(text, quote=False).replace("[", "&#91;").replace("]", "&#93;").replace("\n", " ")


def build(source, rules_path, approval):
    period = approval["period"]
    if (not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period) or approval["project_id"] != "catforge-test"
            or approval["category_code"] != "AC" or not approval["review_ref"].strip()
            or _sha(source.read_bytes()) != approval["source_sha256"]
            or _sha(rules_path.read_bytes()) != approval["rules_sha256"]):
        raise ValueError("Source, rules or scope differ from reviewed batch")
    rules = _rules(rules_path)
    slots, hits, pending = _classify(source, period, rules)
    names = {r.family: r.name for r in rules}
    counts = dict(families=len(names), topics=len(rules), skus=len({s.sku for s in slots}),
                  brands=len({s.brand for s in slots}), slots=len(slots), pending_slots=len(pending),
                  family_skus=len({(h.rule.family, h.source.sku) for h in hits}),
                  family_slots=len({(h.rule.family, h.source) for h in hits}), topic_slots=len(hits))
    if counts != approval["counts"] or _evidence_digest(hits, pending) != approval["reviewed_evidence_sha256"]:
        raise ValueError("Assignments or evidence differ from the reviewed snapshot")

    pages = {}
    root = f"analysis/ac-claim-families-{period}"
    batch = "sources/ac-batch-" + period
    pages_by_topic = defaultdict(list)
    for h in hits:
        pages_by_topic[h.rule.topic].append(h)
    audit = {k: approval[k] for k in ("category_code", "project_id", "version", "review_ref", "source_sha256")}
    audit["rules_sha256"] = _sha(rules_path.read_bytes())

    def page(slug, title, kind, lines, **meta):
        stable = kind in {"claim_family_definition", "claim_topic_definition"}
        header = dict(type="concept" if stable else "analysis", title=title, record_kind=kind,
                      category_code=audit["category_code"], project_id=audit["project_id"])
        if not stable:
            header.update(audit, period=period)
        header.update(meta)
        attrs = "\n".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in header.items())
        if slug in pages:
            raise ValueError(f"Duplicate page {slug}")
        pages[slug] = f"---\n{attrs}\n---\n\n# {title}\n\n" + "\n".join(lines) + "\n"

    intro = [f"事实批次 [[{batch}]]。同款同类计一次。命中证据为厂家宣传；产品实际效果需独立验证。",
             f"共 {counts['families']} 个大类、{counts['topics']} 个具体卖点主题，覆盖 {counts['skus']} 款。",
             f"槽位 {len(slots)} 个，待判读 {len(pending)} 个。", ""]
    for family, name in names.items():
        canonical = "wiki/concepts/ac-claim-family-" + family
        month = f"analysis/ac-claim-family-{period}-{family}"
        family_hits = [h for h in hits if h.rule.family == family]
        sku_count = len({h.source.sku for h in family_hits})
        brand_count = len({h.source.brand for h in family_hits})
        slot_count = len({h.source for h in family_hits})
        intro.append(f"- [[{month}]] {name} · {sku_count} 款 / {brand_count} 个品牌 / {slot_count} 个槽位")
        children = []
        overview = [f"大类 [[{canonical}]] · 当期索引 [[{root}]]",
                    f"{sku_count} 款，{brand_count} 个商详品牌，{slot_count} 个原文槽位。", ""]
        for rule in (r for r in rules if r.family == family):
            topic = "wiki/concepts/ac-claim-topic-" + rule.topic
            children.append(f"- [[{topic}]] {rule.label}")
            page(topic, rule.label, "claim_topic_definition", [f"所属大类 [[{canonical}]] {name}。"],
                 family_code=family, topic_code=rule.topic, review_status="approved")
            grouped = defaultdict(list)
            for h in pages_by_topic[rule.topic]:
                grouped[h.source.sku].append(h)
            models = sorted(grouped)
            overview.extend([f"## {rule.label}", f"具体卖点 [[{topic}]] · {len(models)} 款", ""])
            for start in range(0, len(models), PAGE_MODELS):
                part = start // PAGE_MODELS + 1
                sub = f"analysis/ac-claim-evidence-{period}-{rule.topic}-{part:02d}"
                overview.append(f"- [[{sub}]] · {models[start]} 至 {models[min(start+PAGE_MODELS, len(models))-1]}")
                body = [f"大类 [[{canonical}]] {name} · 具体卖点 [[{topic}]] {rule.label} · 本期归属 [[{month}]]",
                        "同一型号下逐条列出来源。每条引用后的字段、原词与原句标识这条归属的依据。", ""]
                for sku in models[start:start+PAGE_MODELS]:
                    src = grouped[sku][0].source
                    body.append(f"## [[{src.identity}]] {_literal(src.brand)} · {_literal(src.model)}")
                    for h in sorted(grouped[sku], key=lambda x: x.source.number):
                        body.append(f"- [[{h.source.link(period)}]] {h.source.key} · {h.field}命中「{_literal(h.word)}」"
                                    f" · {_literal(h.quote)}")
                    body.append("")
                page(sub, f"{rule.label} · {period} · {part:02d}", "claim_topic_evidence", body,
                     family_code=family, topic_code=rule.topic, review_status="approved_snapshot",
                     confidence="source_literal_match")
        page(canonical, name, "claim_family_definition", ["跨品牌归并以下具体卖点。", "", *children],
             family_code=family, review_status="approved")
        page(month, f"{name} · {period}", "claim_family_snapshot", overview, family_code=family,
             sku_count=sku_count, brand_count=brand_count, slot_count=slot_count, review_status="approved_snapshot")
    if pending:
        queue = f"analysis/ac-claim-pending-{period}"
        lines = [f"本期索引 [[{root}]]。保留原始槽位，待复核后决定归属。", ""]
        lines.extend(f"- [[{s.identity}]] · [[{s.link(period)}]] · {s.key}" for s in pending)
        page(queue, f"空调卖点待判读原文 · {period}", "claim_pending_evidence", lines, review_status="pending")
        intro.append(f"- [[{queue}]] · {len(pending)} 个槽位")
    page(root, f"空调卖点维度 · {period}", "claim_family_index", intro, review_status="approved_snapshot")
    return pages, dict(**audit, period=period, index=root, counts=counts,
                       reviewed_evidence_sha256=approval["reviewed_evidence_sha256"],
                       pages={s: _sha(v.encode()) for s, v in sorted(pages.items())})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--rules", type=Path, default=ASSETS / "rules.tsv")
    parser.add_argument("--approval", type=Path, default=ASSETS / "2026-10.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pages, manifest = build(args.source, args.rules, json.loads(args.approval.read_text(encoding="utf-8")))
    for slug, content in pages.items():
        path = args.out / "pages" / (slug + ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["counts"]), f"{len(pages)} pages")


if __name__ == "__main__":
    main()
