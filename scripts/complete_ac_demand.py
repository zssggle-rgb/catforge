"""Combine positioning evidence and SKU-local inferences for a reviewable market view."""

import argparse
from collections import defaultdict
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ac_demand_candidates import DENIED, SCOPE, csv_file, definitions, matches, sha


DIMENSIONS = ("任务", "关注点")
DIRECT = "原文直接支持"
INFERRED = "本款联合推导"
REJECTED_PREFERENCE = re.compile(r"不(?:关注|在意|看重|重视|追求|需要)")


@dataclass(frozen=True)
class Addition:
    key: str
    code: str
    name: str
    dimension: str
    anchor: re.Pattern
    support: re.Pattern | None
    reason: str


def additions(path, base):
    seen, result = set(), []
    names = {k: (r.dimension, r.name) for k, r in base.items()}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for r in csv.DictReader(stream, delimiter="\t"):
            key, code = r["rule"], r["code"]
            dim, name = r["dimension"], r["name"]
            pair = (dim, name)
            if (key in seen or dim not in DIMENSIONS or not r["reason"] or not name
                    or not all(re.fullmatch("[a-z][a-z0-9-]*", k) for k in (key, code))
                    or (code in names and names[code] != pair)
                    or (code not in names and pair in names.values())):
                raise ValueError(f"Invalid supplemental definition: {key}")
            seen.add(key)
            names[code] = pair
            a = re.compile(r["anchor"], re.I)
            b = None if r["support"] == "-" else re.compile(r["support"], re.I)
            if a.search("") or (b and b.search("")):
                raise ValueError(f"Empty evidence match: {key}")
            result.append(Addition(key, code, name, dim, a, b, r["reason"]))
    return result


def citations(record, pattern, source):
    refs = []
    for s in record["statements"]:
        if (source == "audience" and s["slot"] != 3) or (source == "claims" and s["slot"] == 3):
            continue
        if source == "audience" and REJECTED_PREFERENCE.search(s["text"]):
            continue
        for m in pattern.finditer(s["text"]):
            if DENIED.search(s["text"][:m.start()]):
                continue
            refs.append(dict(evidence_id=f"model_point_comparison:{record['raw_row_id']}:slot{s['slot']}",
                             field=s["field"], start=s["start"]+m.start(), end=s["start"]+m.end(),
                             quote=m[0], original=s["text"], slot=s["slot"]))
            break
    return refs


def supplement(record, policies):
    for rule in policies:
        source = "audience" if rule.dimension == "关注点" or rule.support else "any"
        anchor = citations(record, rule.anchor, source)
        if not anchor:
            continue
        support = citations(record, rule.support, "claims") if rule.support else []
        if rule.support and not support:
            continue
        yield dict(code=rule.code, dimension=rule.dimension, name=rule.name, rule=rule.key,
                   basis=INFERRED if rule.support else DIRECT, reason=rule.reason, anchor=anchor, support=support)


def complete(statements, rule_file, extra_file, scenes, out, *, criteria=None, background=None):
    batch = json.loads(statements.read_text(encoding="utf-8"))
    sm = json.loads((scenes / "manifest.json").read_text(encoding="utf-8"))
    scene_file = scenes / "逐款场景归属.csv"
    if (any(batch.get(k) != v or sm.get(k) != v for k,v in SCOPE.items())
            or batch.get("version") != "ac-demand-statements-v1" or sm["period"] != batch["period"]
            or sm["source_file_id"] != batch["source_file_id"] or sm["statements_sha256"] != sha(statements)
            or sm["rules_sha256"] != sha(rule_file) or sm["files"][scene_file.name] != sha(scene_file)):
        raise ValueError("Scene and demand inputs differ")
    with scene_file.open(encoding="utf-8-sig", newline="") as stream:
        scene_rows = list(csv.DictReader(stream))
    scene_index = {r["SKU"]:r for r in scene_rows}
    records = batch["records"]
    if (not records or len(records) != len(scene_index) or len(scene_rows) != len(scene_index)
            or set(scene_index) != {r["sku"] for r in records}):
        raise ValueError("SKU sets differ")
    base = definitions(rule_file)
    policies = additions(extra_file, base)
    if bool(criteria) != bool(background):
        raise ValueError("Provide both decision criteria and background codes")
    background_codes = set()
    if criteria:
        known = {**base, **{p.code:p for p in policies}}
        background_codes = set(background.read_text(encoding="utf-8").splitlines())
        if not background_codes or not background_codes <= {k for k,r in known.items() if r.dimension in DIMENSIONS}:
            raise ValueError("Unexpected background code")
        policies = [p for p in policies if p.code not in background_codes] + additions(criteria, known)
        if len({p.key for p in policies}) != len(policies) or any(p.code in background_codes for p in policies):
            raise ValueError("Conflicting decision criteria")
    audit = dict(**SCOPE, period=batch["period"], version="ac-demand-full-v2", source_file_id=batch["source_file_id"],
                 statements_sha256=sha(statements), definitions_sha256=sha(rule_file), policy_sha256=sha(extra_file),
                 scene_version=sm["version"], scene_manifest_sha256=sha(scenes / "manifest.json"))
    if criteria:
        audit.update(version="ac-demand-decisions-v1", criteria_sha256=sha(criteria),
                     background_sha256=sha(background), background_codes=sorted(background_codes))
    stats = {d:dict(previous=0, covered=0, direct=0, inference_only=0, recovered_direct=0, recovered_inferred=0)
             for d in DIMENSIONS}
    counts = defaultdict(set)
    rows, recovered = [], []
    named = {r.code:(r.dimension,r.name) for r in base.values()}
    named.update({r.code:(r.dimension,r.name) for r in policies})
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        with (stage / "任务关注点逐条依据.jsonl").open("w", encoding="utf-8") as evidence:
            for record in records:
                sku = record["sku"]
                scene = scene_index[sku]
                if (record["brand"], record["model"], record["raw_row_id"]) != (scene["品牌"], scene["型号"], scene["原表行ID"]):
                    raise ValueError("SKU identity differs")
                identity = dict(sku=sku, brand=record["brand"], model=record["model"], raw_row_id=record["raw_row_id"])
                prior = defaultdict(list)
                for h in matches(record, base):
                    if h["dimension"] in DIMENSIONS and h["code"] not in background_codes:
                        prior[h["code"]].append({k:h[k] for k in ("evidence_id","field","start","end","quote","original","slot")})
                hits = [dict(code=k, name=named[k][1], dimension=named[k][0], basis=DIRECT, rule="v1",
                             anchor=v, support=[], reason=base[k].meaning) for k,v in prior.items()]
                hits.extend(supplement(record, policies))
                basis = defaultdict(set)
                for h in hits:
                    basis[h["code"]].add(h["basis"])
                    evidence.write(json.dumps(dict(**audit, **identity, **h), ensure_ascii=False) + "\n")
                fields = []
                for d in DIMENSIONS:
                    codes = sorted((c for c in basis if named[c][0] == d), key=lambda c:named[c][1])
                    previous = any(c in prior for c in codes)
                    direct = [c for c in codes if DIRECT in basis[c]]
                    inferred = [c for c in codes if DIRECT not in basis[c]]
                    for c in codes:
                        counts[c, DIRECT if c in direct else INFERRED].add(sku)
                    status = DIRECT if direct else INFERRED if inferred else "无依据待核"
                    st = stats[d]
                    st["previous"] += int(previous)
                    st["covered"] += bool(codes)
                    st["direct"] += bool(direct)
                    st["inference_only"] += bool(inferred and not direct)
                    if codes and not previous:
                        st["recovered_direct" if direct else "recovered_inferred"] += 1
                        for h in hits:
                            if h["dimension"] == d:
                                recovered.append([sku,record["brand"],record["model"],d,h["name"],h["basis"],h["reason"],
                                                  h["anchor"][0]["original"], h["support"][0]["original"] if h["support"] else ""])
                    fields.extend([status, "；".join(named[c][1] for c in direct), "；".join(named[c][1] for c in inferred)])
                rows.append([sku,record["brand"],record["model"],record["raw_row_id"],scene["场景大类"],*fields])
        csv_file(stage / "逐款三维归属.csv", ["SKU","品牌","型号","原表行ID","场景",*[v for d in DIMENSIONS for v in
                 (d+"归属依据", d+"（直接支持）",d+"（仅推导）")]],rows)
        csv_file(stage / "原零归属复核明细.csv", ["SKU","品牌","型号","维度","分类","证据类型","归入理由","定位或直接原文","同款卖点原文"],recovered)
        csv_file(stage / "任务关注点分类统计.csv", ["维度","编码","名称","SKU数","直接支持SKU数","仅推导SKU数"],
                 ([d,c,n,len(counts[c,DIRECT]|counts[c,INFERRED]),len(counts[c,DIRECT]),len(counts[c,INFERRED])]
                  for c,(d,n) in named.items() if (c,DIRECT) in counts or (c,INFERRED) in counts))
        files = list(stage.iterdir())
        result = dict(**audit, skus=len(records), scene_coverage=sum(bool(r[4]) for r in rows), dimensions=stats,
                      files={p.name:sha(p) for p in files})
        for p in files:
            p.replace(out / p.name)
        path = stage / "manifest.json"
        path.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
        path.replace(out / path.name)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("statements","rules","extra","scenes","out"):
        cli.add_argument("--"+name,type=Path,required=True)
    cli.add_argument("--criteria", type=Path)
    cli.add_argument("--background", type=Path)
    args = cli.parse_args()
    print(json.dumps(complete(args.statements,args.rules,args.extra,args.scenes,args.out,
                              criteria=args.criteria, background=args.background)["dimensions"],ensure_ascii=False))
