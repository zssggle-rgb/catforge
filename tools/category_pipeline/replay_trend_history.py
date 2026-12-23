"""Verify sealed weekly observations, rebuild reported totals and test prior six-week blocks.

Run in an isolated QA directory with the approved release and the GTM Python environment.
Hold out the entire diagnosis window. The candidate roster is retrospective.
"""
import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from catforge_gtm.decision_inputs import Sales, reported_sales
from check_operating_trends import audit_trends, pooled, require, sign, validate, verify_recent


def pinned(path, digest):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == digest, "文件与指定版本不符")
    return raw


def restore(data, markets, calendar, facts):
    """Validate both original windows before adding optional reported observations."""
    sku = data["own"]["identity"]["sku"]
    inputs = data["decision_inputs"]
    weeks = inputs["weeks"]
    segment = markets["segments"][markets["members"][sku]["segment"]]
    members = set(segment["skus"])
    require(data["weekly_edition"] == calendar and inputs["weeks"] == calendar["weeks"][-8:] and
            segment["name"] == inputs["market"] and sku in members, "周版或市场错位")
    pairs = set()
    for panel in inputs["panels"]:
        ch = panel["channel"]
        cells = {(k, w): facts[k, ch, w] for k in members for w in weeks if (k, ch, w) in facts}
        fixed = {k for k in members if all((k, w) in cells for w in weeks)}
        require(len(members) == panel["members"] and len(fixed) == panel["comparable"] and
                fixed.intersection(panel["series"]) == set(panel["included"]), "固定组成员不符")
        for k, rows in panel["series"].items():
            expected = [facts.get((k, ch, w)) for w in weeks]
            require([Sales(**r) if r else None for r in rows] == expected, "周事实与输入不符")
            if k != sku:
                pairs.add((ch, *sorted([sku, k])))
        for w, row in zip(weeks, panel["totals"], strict=True):
            for field in ("units", "revenue"):
                require(sum(getattr(cells[k, w], field) for k in fixed) == Decimal(row[field]), "固定组总量不符")
        observed = reported_sales(cells, members, weeks)
        for w, row in zip(weeks, observed):
            recorded = [facts[k, ch, w] for k in members if (k, ch, w) in facts]
            require((row is None and not recorded) or (row and row.observed_skus == len(recorded) and
                    all(getattr(row, f) == sum(getattr(r, f) for r in recorded) for f in ("units", "revenue"))),
                    "已报周覆盖或总量不符")
        supplied = [r.model_dump(mode="json") if r else None for r in observed]
        require(panel.get("reported") in (None, supplied), "禁止替换已有周事实")
        panel["reported"] = supplied
    return pairs


def blocks(pairs, weeks, facts):
    for ch, left, right in sorted(pairs):
        for start in range(0, len(weeks)-5, 6):
            window = weeks[start:start+6]
            if not all((k, ch, w) in facts for k in (left, right) for w in window):
                continue
            x, y = [[facts[k, ch, w].units for w in window] for k in (left, right)]
            base = [a+b for a, b in zip(x, y)]
            if not all(base):
                continue
            first, middle, end = [pooled(x, base, (i, i+1)) for i in (0, 2, 4)]
            direction = sign(first, middle)
            if direction:
                yield (ch, left, right), dict(weeks=window[:4], a=x[:4], b=y[:4]), (
                    sign(first, end) == direction, sign(middle, end) == direction)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("inputs", "weekly", "pack"):
        parser.add_argument("--"+key, type=Path, required=True)
    for key in ("inputs", "weekly"):
        parser.add_argument("--"+key+"-sha256", required=True)
    args = parser.parse_args()
    data = [json.loads(line)["data"] for line in pinned(args.inputs, args.inputs_sha256).splitlines()]
    weekly = json.loads(pinned(args.weekly, args.weekly_sha256))
    meta = json.loads((args.pack/"manifest.json").read_bytes())
    markets = json.loads(pinned(args.pack/"markets.json", meta["files"]["markets.json"]))
    facts = {}
    for item in weekly["nodes"]:
        row = item["data"]
        key = row["model_code"], row["channel"], row["period_label"]
        require(key not in facts, "周事实重复")
        if None not in (row["quantity_units"], row["amount_cny"]):
            facts[key] = Sales(units=row["quantity_units"], revenue=row["amount_cny"])
    cases, pairs = [], set()
    for d in data:
        inputs = d["decision_inputs"]
        require(inputs["edition"] == meta["edition"] and d["scope"]["category_code"] == meta["category_code"]
                and d["scope"]["project_id"] == meta["project_id"], "品类或版本不符")
        pairs.update(restore(d, markets, weekly["edition"], facts))
        scope = dict(d["scope"], sku=d["own"]["identity"]["sku"], edition=inputs["edition"], version=d["version"],
                     weeks=inputs["weeks"], segment=inputs["market"], goal="销量及市场份额")
        cases.append(dict(scope=scope, inputs=inputs))
    require(len({c["scope"]["sku"] for c in cases}) == len(data) and cases, "名单错误")
    samples = list(blocks(pairs, weekly["edition"]["weeks"][:-8], facts))
    # Neither the next two weeks nor expert outcomes are present on stdin.
    payload = dict(cases=cases, history=[r for _, r, _ in samples])
    program = Path(__file__).with_name("replay_operating_trends.mjs")
    run = subprocess.run(["node", str(program)], input=json.dumps(payload, default=float),
                         stdout=subprocess.PIPE, text=True, check=True)
    result = json.loads(run.stdout)
    for board, d in zip(result["boards"], data, strict=True):
        audit_trends(board, d)
        print(json.dumps(board, ensure_ascii=False))
    counts = {"separated": Counter(), "remaining": Counter()}
    for recent, (_, row, (held, continued)) in zip(result["segments"], samples, strict=True):
        base = [a+b for a, b in zip(row["a"], row["b"])]
        validate(recent, verify_recent(row["a"], base, row["weeks"]))
        key = "separated" if recent["stability"] == "separated" else "remaining"
        counts[key].update(n=1, held=int(held), continued=int(continued))
    print(json.dumps(dict(candidates=len(pairs), eligible=len({p for p, _, _ in samples}),
                          segments=len(samples), outcomes=counts)))


if __name__ == "__main__":
    main()
