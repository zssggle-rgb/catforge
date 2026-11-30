"""Build a reviewed, evidence-backed AC demand graph for the dedicated test brain."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

from ac_demand_candidates import sha
from complete_ac_demand import DIRECT, INFERRED
from group_ac_demand import read_rows


DIMENSIONS = {"任务": "task", "场景": "scene", "关注点": "concern"}
VERSION = "ac-demand-graph-v1"


@dataclass(frozen=True, order=True)
class Category:
    dimension: str
    code: str
    name: str

    @property
    def slug(self):
        return f"wiki/concepts/ac-demand-{DIMENSIONS[self.dimension]}-{self.code}"

    def month(self, period):
        return f"analysis/ac-demand-{period}-{DIMENSIONS[self.dimension]}-{self.code}"


def checked_input(folder, digest, period, version):
    path = folder / "manifest.json"
    if sha(path) != digest:
        raise ValueError(f"Unapproved input manifest: {folder}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    expected = dict(project_id="catforge-test", category_code="AC", period=period, version=version)
    if any(manifest[k] != v for k, v in expected.items()):
        raise ValueError("Input batch or version differs")
    for name, checksum in manifest["files"].items():
        if Path(name).name != name or sha(folder / name) != checksum:
            raise ValueError(f"Input file differs: {name}")
    return manifest


def page(title, kind, lines, **attributes):
    meta = dict(type="concept" if kind == "demand_category" else "analysis", title=title,
                record_kind=kind, project_id="catforge-test", category_code="AC", **attributes)
    header = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in meta.items())
    return f"---\n{header}\n---\n\n# {title}\n\n" + "\n".join(lines) + "\n"


def profile_slug(period, sku):
    return f"analysis/ac-demand-profile-{period}-{sku.lower()}"


def refs_for(hit, period):
    groups = [("原文", [hit])] if hit["dimension"] == "场景" else [
        ("归属依据", hit["anchor"]), ("联合依据", hit["support"])]
    if not groups[0][1] or hit.get("basis") == INFERRED and not hit["support"]:
        raise ValueError("Missing assignment evidence")
    lines = []
    for role, items in groups:
        for item in items:
            slot = item["slot"]
            eid = f"model_point_comparison:{hit['raw_row_id']}:slot{slot}"
            if item["evidence_id"] != eid or not item["quote"] or item["quote"] not in item["original"]:
                raise ValueError(f"Invalid source reference for {hit['sku']}")
            source = f"sources/ac-claim-{period}-{hit['sku'].lower()}-slot{slot}"
            lines.append(f"  - {role} [[{source}]] · {eid} · {item['field']} "
                         f"[{item['start']},{item['end']}) · {item['quote']} ｜ {item['original']}")
    return lines


def build(scenes, demand, approval):
    period = approval["period"]
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Invalid period")
    sc = checked_input(scenes, approval["scenes_manifest"], period, "ac-scene-groups-v4")
    dm = checked_input(demand, approval["demand_manifest"], period, "ac-decision-groups-v2")
    if sc["source_file_id"] != dm["source_file_id"] or sc["skus"] != dm["skus"]:
        raise ValueError("Source snapshots differ")
    audit = dict(period=period, version=VERSION, review_ref=approval["review_ref"],
                 review_status="approved_test_snapshot", source_file_id=dm["source_file_id"],
                 scenes_manifest=approval["scenes_manifest"], demand_manifest=approval["demand_manifest"])
    roster = {row["SKU"]: row for row in read_rows(demand / "逐款归并明细.csv")}
    if len(roster) != dm["skus"] or any(not re.fullmatch(r"AC[0-9]+", sku) for sku in roster):
        raise ValueError("SKU roster differs")
    categories = {}
    expected_counts = {}
    for row in read_rows(scenes / "场景大类统计.csv"):
        cat = Category("场景", row["场景编码"], row["场景大类"])
        expected_counts[cat] = int(row["SKU数"])
    for row in read_rows(demand / "分类与款数.csv"):
        cat = Category(row["维度"], row["编码"], row["归并名称"])
        expected_counts[cat] = int(row["SKU数"])
    for cat in expected_counts:
        if cat.dimension not in DIMENSIONS or not re.fullmatch(r"[a-z0-9-]+", cat.code):
            raise ValueError("Invalid dimension or category code")
        categories[cat.dimension, cat.code] = cat
    if len(categories) != len(expected_counts):
        raise ValueError("Duplicate category code")

    evidence = defaultdict(lambda: defaultdict(list))
    for file in [scenes / "逐款场景原文.jsonl", demand / "归并后的逐条依据.jsonl"]:
        with file.open(encoding="utf-8") as stream:
            for line in stream:
                hit = json.loads(line)
                sku, dim = hit["sku"], hit["dimension"]
                cat = categories[dim, hit["group_code"]]
                if (hit["group_name"] != cat.name or hit["source_file_id"] != dm["source_file_id"]
                        or hit["period"] != period or roster[sku]["原表行ID"] != hit["raw_row_id"]):
                    raise ValueError("Evidence refers to a different category, SKU or period")
                evidence[sku][cat].append(hit)

    pages = {}
    members = defaultdict(dict)
    batch = f"sources/ac-batch-{period}"
    index = f"analysis/ac-demand-{period}"
    for sku, row in sorted(roster.items()):
        hits = evidence[sku]
        lines = [f"本款 [[sources/ac-sku-{sku.lower()}]] · 批次 [[{batch}]] · 原表行 {row['原表行ID']}。"]
        for dim in DIMENSIONS:
            direct, inferred = set(), set()
            for cat, detail in sorted(hits.items()):
                if cat.dimension != dim:
                    continue
                kinds = {h.get("basis", DIRECT) for h in detail}
                if not kinds <= {DIRECT, INFERRED}:
                    raise ValueError("Unknown evidence basis")
                basis = DIRECT if DIRECT in kinds else INFERRED
                (direct if basis == DIRECT else inferred).add(cat.name)
                members[cat][sku] = basis
                lines.extend(["", f"## {dim} · {cat.name}", f"[[{cat.slug}]] · {basis}"])
                for hit in detail:
                    lines.append(f"- {hit['name']} · {hit.get('basis', DIRECT)} · {hit.get('reason', '厂家原文明确提及场景')}")
                    lines.extend(refs_for(hit, period))
            for actual, text in ([(direct, row["场景"])] if dim == "场景" else [
                    (direct, row[f"{dim}（直接支持）"]), (inferred, row[f"{dim}（仅推导）"])]):
                if actual != set(filter(None, text.split("；"))):
                    raise ValueError(f"Reviewed SKU assignments differ for {sku}/{dim}")
        pages[profile_slug(period, sku)] = page(f"{row['品牌']} {row['型号']} · {sku} · 厂家定位 {period}",
                "demand_sku_profile", lines, sku=sku, raw_row_id=row["原表行ID"], **audit)

    overview = [f"来源 [[{batch}]] · {len(roster)} 款。各维度独立按型号去重。"]
    for cat, expected in sorted(expected_counts.items()):
        batch_members = members[cat]
        if len(batch_members) != expected:
            raise ValueError(f"Reviewed category count differs: {cat}")
        attr = dict(dimension=cat.dimension, group_code=cat.code)
        pages[cat.slug] = page(cat.name, "demand_category",
                [f"空调{cat.dimension}分类。按反向引用可查各期型号及相应证据。"], **attr)
        monthly = cat.month(period)
        lines = [f"分类 [[{cat.slug}]]。当期总览 [[{index}]]。共 {expected} 款。", ""]
        for sku, basis in sorted(batch_members.items()):
            lines.append(f"- [[sources/ac-sku-{sku.lower()}]] · {basis} · [[{profile_slug(period, sku)}]]")
        pages[monthly] = page(f"{period} · {cat.dimension} · {cat.name}", "demand_category_members",
                              lines, sku_count=expected, **attr, **audit)
        overview.append(f"- {cat.dimension} · {cat.name} · {expected} 款 [[{monthly}]]")
    pages[index] = page(f"{period} 空调用户任务、场景与关注点", "demand_graph_index", overview, **audit)
    counts = {dim: dict(categories=sum(c.dimension == dim for c in members),
                        skus=len({s for c in members if c.dimension == dim for s in members[c]}),
                        memberships=sum(len(members[c]) for c in members if c.dimension == dim))
              for dim in DIMENSIONS}
    manifest = dict(**audit, skus=len(roster), counts=counts,
                    pages={k: hashlib.sha256(v.encode()).hexdigest() for k, v in pages.items()})
    return pages, manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("scenes", "demand", "out", "approval"):
        cli.add_argument("--" + arg, type=Path, required=True)
    args = cli.parse_args()
    pages, manifest = build(args.scenes, args.demand, json.loads(args.approval.read_text()))
    for slug, body in pages.items():
        path = args.out / "pages" / (slug + ".md")
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="utf-8")
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest["counts"], ensure_ascii=False), f"{len(pages)} pages")


if __name__ == "__main__":
    main()
