"""Compare frozen demand and link results without a provider, a worker or a graph write."""

import argparse
from pathlib import Path
from types import SimpleNamespace

from analysis import digest, packed, require
from demand_view import build
from evidence_check import inspect_candidate
from link_inputs import validate_inputs
from link_review import confirmed_subset
from product_material import ProductMaterial, fingerprint, pinned, write_new
from sku_acceptance import inspect_recoveries
from sku_batch import identifier
from sku_chain import links
from sku_checkpoint import CheckpointError, program_hash, read
from source_material import load_material


class Recorded:
    def __init__(self, folder, receipt):
        self.folder = folder
        self.steps = receipt["steps"]
        self.count = 0

    def record(self, group, name):
        step = read(self.folder / group / (name + ".json"))
        require(fingerprint(step) == self.steps[group][name], "历史步骤摘要不符")
        return step

    def run(self, group, name, function):
        step = self.record(group, name)
        offset = 0

        def ask(prompt):
            nonlocal offset
            key = fingerprint([step["token"], offset, digest(prompt.encode())])
            if offset >= len(step["calls"]) or key != step["calls"][offset][0]:
                raise CheckpointError("请求变化，禁止借用旧回复")
            row = read(self.folder / "calls" / (key + ".json"))
            if row["key"] != key or fingerprint(row["reply"]) != row["sha"] or row["sha"] != step["calls"][offset][1]:
                raise CheckpointError("回复不符合原封存记录")
            offset += 1
            self.count += 1
            return row["reply"]

        result = function(ask)
        require(offset == len(step["calls"]), "未重放全部步骤调用")
        return result


def compare_one(src, groups, records):
    product = groups["product"]["value"]
    approval = groups["product"]["approval"]
    reference = records.record("product", "reference")["value"]
    if product.get("isolated"):
        saved = [records.record("product", name)["value"] for name in records.steps["product"]
                 if name.endswith(".isolate")]
        reference, = [entry["reference"] for entry in saved if entry["product"] == product]
    blind = records.record("demand", "reference")["value"]
    pairs = groups["demand"]["pairs"]
    old = groups["demand"]["value"]
    prior = groups["links"]["value"]
    require(old == records.record("demand", "view")["value"], "需求视图与原件不符")
    before = validate_inputs(src, product, approval, old, blind, pairs, partial=True)
    reverse = records.record("links", "reference")["value"]
    require(confirmed_subset(before, groups["links"]["proposals"], reverse) == prior, "旧关联未通过复核")
    current = records.run("demand", "view", lambda ask: build(
        src, blind, pairs, ask, partial=True, product_review=(product, approval, reference)))
    data = validate_inputs(src, product, approval, current, blind, pairs, partial=True)
    refs = {}

    def step(name, function):
        result = records.run("links", name, function)
        if name == "reference":
            refs[name] = result
        return result

    case, proposals = links(data, step)
    after = case.links
    require(confirmed_subset(data, proposals, refs["reference"]) == after, "新关联未通过反向复核")
    inspect_recoveries(data, after)
    for key, direction in before.directions.items():
        require(data.directions.get(key) == direction and prior["rows"].get(key) == after["rows"].get(key),
                "已有通过项发生非预期变化")
    require(prior["held"] == after["held"] and prior["aliases"] == after["aliases"], "既有争议或别名发生变化")
    require(data.directions.keys() - before.directions.keys() == data.narrowed.keys()
            and old["pending"].keys() == current["pending"].keys() | data.narrowed.keys(),
            "局部修订越界")
    for key, problem in old["pending"].items():
        if key in data.narrowed:
            require(data.narrowed[key]["original"] == problem and case.responses(key), "丢失原决定或没有直接证据")
        else:
            require(current["pending"][key] == problem, "待核被错误改写")
    return dict(identity=src.source["identity"], review_status="candidate", replies=records.count,
                questions=blind["tests"], before=old, after=current, prior=prior, current=after,
                proposals=proposals, reference=refs["reference"])


def compare_batch(deployment, plan_sha, report_sha):
    cfg = pinned(deployment, plan_sha)
    folder = deployment.parent / "candidates" / identifier(cfg["run_id"])
    report = pinned(folder / "report.json", report_sha)
    order = report["order"]
    rows = {identifier(r["sku"]): r for r in cfg["scope"]}
    require(report["finished"] and order["deployment_sha256"] == plan_sha
            and cfg["action"] == order["action"] == "build_sku_profiles"
            and order["program_sha256"] == cfg["program_sha256"] and order["scope_sha256"] == fingerprint(cfg["scope"])
            and order["run_id"] == cfg["run_id"] and len(rows) == len(cfg["scope"]) == order["count"]
            and rows.keys() == report["results"].keys() and rows, "未锁定批次范围")
    inputs = dict(cfg["input"], run=(deployment.parent / cfg["input"]["run"]).resolve())
    results = {}
    for key, entry in rows.items():
        base = folder / key
        info = report["results"][key]
        receipt = read(base / "receipt.json")
        require(fingerprint(receipt) == info["receipt"] and receipt["order"] == order and receipt["sku"] == key
                and receipt["sha256"] == info["sha256"] and info["state"] in ("partial", "complete"), "回执不符")
        bundle = pinned(base / "bundle.json", info["sha256"])
        groups = bundle["groups"]
        raw = load_material(SimpleNamespace(**inputs, **entry))
        facts = groups["facts"]["value"]
        require(bundle["identity"] == raw.identity and inspect_candidate(raw, facts)["status"] == "verified",
                "原始凭据复核失败")
        sha = digest((packed(facts) + "\n").encode())
        require(sha == groups["facts"]["sha256"] and entry["evidence_sha256"] in (None, sha), "原件摘要错误")
        results[key] = compare_one(ProductMaterial(facts, raw.fields, sha), groups, Recorded(base, receipt))
    return dict(order=order, report_sha256=report_sha, program_sha256=program_hash(), results=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("plan_sha")
    parser.add_argument("report_sha")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.deployment.resolve().parent / "candidates"):
        parser.error("输出须在封存目录之外")
    result = compare_batch(args.deployment.resolve(), args.plan_sha, args.report_sha)
    print(packed(dict(sha256=write_new(args.output, result), count=len(result["results"]))))
