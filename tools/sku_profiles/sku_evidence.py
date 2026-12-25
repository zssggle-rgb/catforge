"""Single-SKU candidate from the existing profile input. No LLM or publication."""

import argparse
import json
import re
import time
from pathlib import Path
from typing import TypedDict

from analysis import digest, facts, packed, require
from source_material import Identity, Material, load_material


class Candidate(TypedDict):
    identity: Identity
    source_slots: dict
    parameters: dict
    origins: dict
    unknown: dict


def _anchors(entry):
    # Locations, not semantic splits. Keep repeated occurrences and distinguish title from body.
    return [[field, match.start(), match.end(), match.group()]
            for field in ("title", "description")
            for match in re.finditer(r"[^，。！？；\n]+", entry[field] or "") if match.group().strip()]


def generate(src: Material) -> Candidate:
    sp = src.mapping["inputs"]["sku_selling_points"]
    dim = src.mapping["inputs"]["sku_attributes"]
    config = {"statement_source": sp["table"].split(".")[-1], "parameter_source": dim["table"].split(".")[-1]}
    statements = {packed(s): s for s in src.product["statements"]}
    projected = facts(dict(src.product, statements=list(statements.values())), config, src.identity["sku"])
    origins, gaps = {}, {}
    # The inventory omits empty fields. Preserve those holes, without treating them as negative evidence.
    for field in dim["parameter_fields"]:
        if "P." + field not in src.nodes:
            gaps["P." + field] = dict(state="unknown", row=src.identity["sku"], field=field,
                                      raw=src.attributes[field])
    for group in sp["slot_groups"]:
        for number in group["slots"]:
            ref = f"E{number}"
            columns = {key: v.format(slot=number) for key, v in sp["slot_columns"].items()}
            if ref not in src.nodes:
                gaps[ref] = dict(state="unknown", row=src.statements[sp["row_id"]], columns=columns,
                                 raw={key: src.statements[col] for key, col in columns.items()})
            else:
                data = src.nodes[ref]["data"]
                values = (data["title"], data["description"])
                if all((v.strip() if isinstance(v, str) else v) in src.mapping["fact_rules"]["unknown_values"]
                       for v in values):
                    # Keep the source pointer, but a label alone cannot supply a quotation.
                    projected["source_slots"].pop(ref, None)
                    gaps[ref] = dict(state="unknown", reason="仅有栏目标签，不能作为产品承诺",
                                     node=src.nodes[ref]["id"], row=src.statements[sp["row_id"]],
                                     columns=columns, raw={k: src.statements[c] for k, c in columns.items()})
    for ref, entry in projected["source_slots"].items():
        node = src.nodes.get(ref)
        if node is None:
            continue
        data = node["data"]
        origins[ref] = dict(node=node["id"], source_file_id=src.identity["manifest"],
                            raw_row_id=entry["row_id"], table=data["source_table"], period=data["period"],
                            time=data["source_time"], tag=data["tag"], anchors=_anchors(entry),
                            columns={k: v.format(slot=entry["slot"]) for k, v in sp["slot_columns"].items()})
    for ref, item in projected["parameters"].items():
        node = src.nodes.get(ref)
        if node is None:
            continue
        term = src.fields.get(item["field"], {})
        status = term.get("status", "待核")
        origins[ref] = dict(node=node["id"], source_file_id=src.identity["manifest"],
                            raw_row_id=node["evidence"]["model_code"], table=node["evidence"]["table"],
                            time=node["evidence"]["source_time"], field=item["field"], definition=status,
                            unit=term.get("unit") if status == "已确认" else None,
                            state="explicit_negative" if item["raw"] is False or item["raw"] == "否" else "recorded")
    return Candidate(identity=dict(src.identity), **projected, origins=origins, unknown=gaps)


def _save(path, data):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(packed(data) + "\n")


def _await_order(args, timeout=85):
    """Only trigger a pinned generation. The agent cannot select commands, paths or verification."""
    request = args.request
    require(args.action == "generate" and not args.output.exists(), "任务单只允许新建单款候选")
    folder = Path(__file__).resolve().parent
    files = [folder / name for name in ("analysis.py", "sku_evidence.py", "source_material.py", "sku_identity.py")]
    files.append(folder.parent / "fact_graph/review.py")
    checksum = digest(b"".join(f.read_bytes() for f in files))
    expected = dict(action="generate_sku_evidence", run_id=args.output.stem, sku=args.sku, model=args.model,
                    brand=args.brand, category_code=args.category, manifest=args.manifest, brain=args.brain,
                    source=args.source, dictionary=args.dictionary, program_sha256=checksum)
    return wait_for_order(request, expected, timeout)


def wait_for_order(request, expected, timeout=85):
    deadline = time.monotonic() + timeout
    while not request.is_file():
        if time.monotonic() >= deadline:
            raise TimeoutError("等待 OpenClaw 单款任务单超时")
        time.sleep(0.5)
    require(not request.is_symlink() and request.stat().st_size <= 4096, "任务单无效")
    data = request.read_bytes()
    require(json.loads(data) == expected, "任务单与单款范围或程序版本不符")
    return dict(run_id=expected["run_id"], program_sha256=expected["program_sha256"], request_sha256=digest(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("generate", "verify", "repair"))
    parser.add_argument("run", type=Path)
    for field in ("sku", "model", "category", "brand", "manifest", "brain", "source", "dictionary"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    receipt = _await_order(args) if args.request else {}
    src = load_material(args)
    if args.action == "generate":
        require(args.input is None, "生成不读取验收结果")
        candidate = generate(src)
        _save(args.output, candidate)
        print(packed(dict(sku=args.sku, slots=len(candidate["source_slots"]), parameters=len(candidate["parameters"]),
                          sha256=digest(args.output.read_bytes()), **receipt)))
        return

    from evidence_check import inspect_candidate, repair

    require(args.input and args.expected_sha256, "检查和纠错须指定原候选及摘要")
    content = args.input.read_bytes()
    require(digest(content) == args.expected_sha256, "旧版指令或候选已改变")
    candidate = json.loads(content)
    if args.action == "repair":
        _save(args.output, repair(src, candidate))
        print(packed(dict(sku=args.sku, previous=args.expected_sha256, sha256=digest(args.output.read_bytes()))))
        return
    report = inspect_candidate(src, candidate)
    report.update(candidate_sha256=args.expected_sha256, identity=src.identity)
    _save(args.output, report)
    print(packed({k: v for k, v in report.items() if k != "identity"}))
    if report["changes"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
