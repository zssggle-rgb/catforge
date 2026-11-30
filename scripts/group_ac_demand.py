"""Roll up the evidence-backed AC demand view without changing SKU membership."""

import argparse
import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ac_demand_candidates import SCOPE, csv_file, sha
from complete_ac_demand import DIMENSIONS, DIRECT, INFERRED


@dataclass(frozen=True)
class Group:
    dimension: str
    code: str
    name: str


def read_rows(path, delimiter=","):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def load_groups(path):
    lookup, groups, names = {}, set(), set()
    for row in read_rows(path, "\t"):
        d, code, name = row["dimension"], row["group"], row["name"]
        if d not in DIMENSIONS or not code or not name or (d, code) in groups or (d, name) in names:
            raise ValueError("Invalid or duplicate group")
        group = Group(d, code, name)
        groups.add((d, code))
        names.add((d, name))
        for member in row["members"].split(","):
            if not member or (d, member) in lookup:
                raise ValueError("Invalid or repeated detail")
            lookup[d, member] = group
    counts = Counter(d for d, _ in groups)
    if any(not 1 <= counts[d] <= 15 for d in DIMENSIONS):
        raise ValueError("Each dimension needs between 1 and 15 groups")
    return lookup


def regroup(source, policy, out):
    manifest_file = source / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if (any(manifest.get(k) != v for k,v in SCOPE.items()) or manifest["version"] not in ("ac-demand-full-v2","ac-demand-decisions-v1")
            or source.resolve() == out.resolve()):
        raise ValueError("Expected a separate output and a versioned AC demand input")
    roster = source / "逐款三维归属.csv"
    evidence = source / "任务关注点逐条依据.jsonl"
    for path in (roster, evidence):
        if sha(path) != manifest["files"][path.name]:
            raise ValueError("Input hash mismatch")
    lookup = load_groups(policy)
    rows = read_rows(roster)
    skus = {r["SKU"]:r for r in rows}
    if len(skus) != len(rows) or len(rows) != manifest["skus"]:
        raise ValueError("Invalid SKU list")
    basis = defaultdict(set)
    original = defaultdict(set)
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        with evidence.open(encoding="utf-8") as stream, (stage / "归并后的逐条依据.jsonl").open("w", encoding="utf-8") as dest:
            for line in stream:
                h = json.loads(line)
                sku, dim, kind = h["sku"], h["dimension"], h["basis"]
                group = lookup.get((dim, h["code"]))
                if not group or kind not in (DIRECT, INFERRED) or sku not in skus or h["raw_row_id"] != skus[sku]["原表行ID"]:
                    raise ValueError("Unknown detail, evidence type or SKU")
                basis[sku, group].add(kind)
                original[sku, dim, kind].add(h["name"])
                dest.write(json.dumps(dict(**h, group_code=group.code, group_name=group.name), ensure_ascii=False) + "\n")
        groups = list(dict.fromkeys(lookup.values()))
        counts, totals = Counter(), Counter()
        grouped_rows = []
        for r in rows:
            sku = r["SKU"]
            fields = [sku, r["品牌"], r["型号"], r["原表行ID"], r["场景"]]
            for dim in DIMENSIONS:
                direct = original[sku, dim, DIRECT]
                inferred = original[sku, dim, INFERRED] - direct
                for leaf_names, suffix in ((direct,"直接支持"), (inferred,"仅推导")):
                    expected = set(filter(None, r[f"{dim}（{suffix}）"].split("；")))
                    if expected != leaf_names:
                        raise ValueError("Evidence differs from SKU detail assignments")
                totals[dim] += bool(direct or inferred)
                by_kind = {DIRECT:[], INFERRED:[]}
                for g in groups:
                    if g.dimension != dim or not basis.get((sku,g)):
                        continue
                    kind = DIRECT if DIRECT in basis[sku,g] else INFERRED
                    by_kind[kind].append(g.name)
                    counts[g,kind] += 1
                fields.extend("；".join(by_kind[k]) for k in (DIRECT, INFERRED))
            grouped_rows.append(fields)
        if any(totals[d] != manifest["dimensions"][d]["covered"] for d in DIMENSIONS):
            raise ValueError("Coverage differs from the source")
        ordered = sorted(groups, key=lambda g:(DIMENSIONS.index(g.dimension), -sum(counts[g,k] for k in (DIRECT,INFERRED)), g.code))
        csv_file(stage / "分类与款数.csv", ["维度","编码","归并名称","SKU数","有直接支持","仅本款推导"],
                 ([g.dimension,g.code,g.name,counts[g,DIRECT]+counts[g,INFERRED],counts[g,DIRECT],counts[g,INFERRED]] for g in ordered))
        csv_file(stage / "逐款归并明细.csv",
                 ["SKU","品牌","型号","原表行ID","场景",*[f"{d}（{s}）" for d in DIMENSIONS for s in ("直接支持","仅推导")]],grouped_rows)
        files = list(stage.iterdir())
        result = dict(**SCOPE, version="ac-decision-groups-v2" if manifest["version"] == "ac-demand-decisions-v1" else "ac-demand-groups-v1",
                      period=manifest["period"], skus=len(rows),
                      source_file_id=manifest["source_file_id"], source_manifest_sha256=sha(manifest_file),
                      groups_sha256=sha(policy), covered=dict(totals), files={p.name:sha(p) for p in files})
        for p in files:
            p.replace(out / p.name)
        m = stage / "manifest.json"
        m.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        m.replace(out / m.name)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("source","groups","out"):
        cli.add_argument("--"+arg, type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(regroup(args.source,args.groups,args.out)["covered"], ensure_ascii=False))
