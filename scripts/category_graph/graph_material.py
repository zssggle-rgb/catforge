"""Freeze SKU facts, both price sources and attributable manufacturer evidence."""
import argparse
import hashlib
import json
import tempfile
from collections import Counter, defaultdict
from pathlib import Path


PRICE_TABLES = ("t_goods_price_monitor", "t_daily_checker_data")
FIELDS = ("tag", "title", "description")


def clean(value):
    text = "" if value is None else str(value).strip()
    return "" if text.casefold() in {"", "-", "—", "null"} else text


def records(path):
    with path.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("需要 JSON 对象")
                yield row
            except ValueError as exc:
                raise ValueError(f"{path.name} 第 {number} 行无效") from exc


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def write_lines(path, rows):
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def save_batch(out, generate):
    """Install a complete immutable result or verify an identical retry."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        result = generate(stage)
        result["files"] = {p.name: sha(p) for p in stage.iterdir()}
        (stage / "manifest.json").write_text(json.dumps(result, ensure_ascii=False,
                                                        sort_keys=True, indent=2) + "\n")
        try:
            stage.rename(out)
        except OSError:
            if not out.is_dir() or {p.name: sha(p) for p in stage.iterdir()} != {
                    p.name: sha(p) for p in out.iterdir()}:
                raise ValueError(f"输出目录已有其他内容，请使用新批次目录 {out}")
    return result


def prepare(facts_path, prices_path, out):
    facts = {}
    scope = None
    for fact in records(facts_path):
        current = {k: fact[k] for k in ("project_id", "category_code", "period")}
        if scope is not None and scope != current:
            raise ValueError("事实文件混有其他批次")
        scope = current
        sku = clean(fact["sku"])
        if not sku or sku in facts or not clean(fact["raw_row_id"]):
            raise ValueError("型号或原表行缺失、型号重复")
        facts[sku] = fact
    if not facts:
        raise ValueError("事实文件为空")

    observations, by_sku, price_counts = {}, defaultdict(lambda: defaultdict(list)), Counter()
    for raw in records(prices_path):
        table, code = raw["source"], clean(raw["model_code"])
        key = (table, str(raw["raw_row_id"]))
        if (table not in PRICE_TABLES or key in observations or not clean(raw["raw_row_id"])
                or not str(raw["day"]).startswith(scope["period"] + "-")):
            raise ValueError("价控来源、月份或唯一行键无效")
        # Only link a source SKU code. Inconsistent model/brand needs review.
        sku = facts.get(code)
        status = "unresolved"
        if sku:
            params = sku["parameters"] or {}
            aliases = {clean(sku["model"]).casefold(), clean(params.get("model_name")).casefold()}
            brands = {clean(sku["brand"]).casefold(), clean(params.get("brand_name")).casefold(),
                      clean(params.get("sub_brand_name")).casefold()}
            model, brand = clean(raw.get("model")).casefold(), clean(raw.get("brand")).casefold()
            status = "conflict" if (model and model not in aliases or brand and brand not in brands) else "exact_code"
            if status == "exact_code":
                by_sku[code][table].append(key[1])
        observations[key] = {**raw, "identity_status": status}
        price_counts[(table, status)] += 1

    evidence = {}
    slots_by_role = Counter()
    by_dimension = {"positioning": set(), "claim": set()}
    for sku, fact in sorted(facts.items()):
        slot_ids = set()
        for slot in fact["slots"]:
            n = slot["slot"]
            if n in slot_ids or not isinstance(n, int) or not 1 <= n <= 13:
                raise ValueError(f"无效或重复的槽位 {sku}")
            slot_ids.add(n)
            fields = {f: clean(slot[f]) for f in FIELDS if clean(slot[f])}
            if not fields:
                continue
            key = f"{fact['source']}:{fact['raw_row_id']}:slot{n}"
            if key in evidence:
                raise ValueError(f"证据编号重复 {key}")
            role = "positioning" if n == 3 else "claim"
            evidence[key] = {"sku": sku, "evidence_id": key, "role": role, "fields": fields,
                             "source": fact["source"], "raw_row_id": fact["raw_row_id"], "slot": n}
            slots_by_role[role] += 1
            by_dimension[role].add(sku)
    def generate(stage):
        write_lines(stage / "sku_facts.jsonl", ({**facts[k], "price_observation_ids": {
            t: sorted(by_sku[k][t]) for t in PRICE_TABLES}} for k in sorted(facts)))
        write_lines(stage / "price_observations.jsonl", (observations[k] for k in sorted(observations)))
        write_lines(stage / "evidence.jsonl", (evidence[k] for k in sorted(evidence)))
        phrases = defaultdict(list)
        for row in evidence.values():
            for field, text in row["fields"].items():
                phrases[(row["role"], field, text)].append(row)
        def expression_index():
            for (role, field, text), rows in sorted(phrases.items()):
                skus = {row["sku"] for row in rows}
                yield {"role": role, "field": field, "text": text, "sku_count": len(skus),
                       "brand_count": len({facts[sku]["brand"] for sku in skus}),
                       "evidence_ids": sorted(row["evidence_id"] for row in rows)}
        write_lines(stage / "source_expressions.jsonl", expression_index())
        return {**scope, "version": "graph-material-v1", "review_status": "source_snapshot",
                "sources": {"facts": sha(facts_path), "prices": sha(prices_path)},
                "skus": len(facts), "brands": len({x["brand"] for x in facts.values()}),
                "source_slots": dict(slots_by_role), "source_coverage": {k: len(v) for k,v in by_dimension.items()},
                "trade_rows": sum(t["raw_rows"] for x in facts.values() for t in x["trades"]),
                "price_summary": {t: {"rows": sum(n for (table,_),n in price_counts.items() if table == t),
                    "matched_rows": price_counts[t,"exact_code"], "conflicting_rows": price_counts[t,"conflict"],
                    "unresolved_rows": price_counts[t,"unresolved"],
                    "matched_skus": sum(bool(by_sku[k][t]) for k in facts)} for t in PRICE_TABLES}}
    return save_batch(out, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("facts", "prices", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.facts, args.prices, args.out), ensure_ascii=False))
