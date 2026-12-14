"""Run as the existing graph publisher. Export only verified, immutable inputs for the reader."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import NotRequired, TypedDict


class Plan(TypedDict):
    index: str
    brain: str
    category: str
    instance: str
    source: str
    project: str
    scope_sha256: str
    board_receipts: list[str]
    evidence: bool
    observations: NotRequired[str]
    observations_sha256: NotRequired[str]
    knowledge: NotRequired[dict[str, dict[str, str]]]
    field_dictionary: NotRequired[str]


def read(path):
    return json.loads(Path(path).read_bytes())


def require(ok):
    if not ok:
        raise ValueError("图入口、回执、实例或授权范围已变化，停止发布")


def write(path, value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with path.open("x", encoding="utf-8") as file:
        file.write(data + "\n")


def copy_files(source, destination, names):
    destination.mkdir()
    for name in names:
        src = source / name
        require(src.is_file() and not src.is_symlink())
        shutil.copyfile(src, destination / name)


def export(plan: Plan, destination: Path, current):
    # No factory modules or credentials in the serving process. Never mutate the active directory.
    require(not any(destination.iterdir()))
    index = Path(plan["index"])
    record = read(index)
    category = plan["category"]
    item = record["categories"][category]
    require(record["published"] is True and record["coverage_met"] is True and record["status"] == "verified"
            and item["brain_id"] == plan["instance"] and item["scope"]["category_code"] == category
            and item["scope"]["project_id"] == plan["project"])
    work = Path(item["work"])
    scope_path = work / "excel-scope.json"
    raw = scope_path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == plan["scope_sha256"])
    access = json.loads(raw)
    facts = read(work / "facts-verify.json")
    scope = dict(item["scope"], instance=plan["instance"], source_id=plan["source"],
                 fact_manifest_hash=facts["manifest_sha256"])
    grant = dict(own=access["anchors"], competitors=access["candidates"], evidence=plan["evidence"])
    copy_files(work / "facts", destination / "facts", ["manifest.json", "nodes.jsonl", "edges.jsonl"])
    write(destination / "facts-verify.json", facts)
    release = dict(scope=scope, mode="choices", facts="facts", facts_verify="facts-verify.json",
                   grant=grant, rankings=[])
    observed = {}

    def pointer(slug, filename):
        state = current(slug)
        require(slug not in observed)
        observed[slug] = state
        write(destination / filename, state)
        return state

    def package(name, receipt, directory=None, *, semantic=False):
        slug = receipt["current_entry"]
        if semantic:
            require(slug in choice["upstream"])
            state = observed[slug]
            write(destination / (name + "-current.json"), state)
        else:
            state = pointer(slug, name + "-current.json")
        require(state["manifest_sha256"] == receipt["manifest_sha256"] and state["entry"] == receipt["entry"]
                and receipt["status"] == "verified" and receipt["is_current"] is True
                and receipt["source"] == plan["source"] and receipt["brain_id"] == plan["instance"])
        if directory is None:
            directory = work / "packages" / state["graph"] / state["batch"]
            require(directory.resolve().is_relative_to((work / "packages").resolve()))
        files = ["manifest.json", "review.json", "edges.jsonl"]
        if semantic:
            files.extend(["nodes.jsonl", "fact-references.jsonl"])
        copy_files(directory, destination / name, files)
        write(destination / (name + "-verify.json"), receipt)
        return dict(graph=state["graph"], current=name + "-current.json", verify=name + "-verify.json",
                    manifest_sha256=state["manifest_sha256"], package=name)

    choice = package("choice", read(index.parent / (category + "-verify.json")), Path(item["package"]))
    choice["upstream"] = {}
    for n, (slug, digest) in enumerate(sorted(read(destination / "choice/manifest.json")["upstream"].items())):
        filename = f"upstream-{n}.json"
        require(pointer(slug, filename)["manifest_sha256"] == digest)
        choice["upstream"][slug] = filename
    release["choices"] = choice
    for n, (domain, spec) in enumerate(sorted(plan.get("knowledge", {}).items())):
        require(plan["evidence"])
        binding = package(f"knowledge-{n}", read(spec["verify"]), Path(spec["package"]), semantic=True)
        release.setdefault("knowledge", {})[domain] = binding
    if "field_dictionary" in plan:
        require("parsed" in release.get("knowledge", {}))
        dictionary = Path(plan["field_dictionary"])
        require(dictionary.is_file() and not dictionary.is_symlink())
        shutil.copyfile(dictionary, destination / "fields.json")
        release["field_dictionary"] = "fields.json"
    for n, path in enumerate(plan["board_receipts"]):
        name = f"board-{n}"
        binding = package(name, read(path))
        manifest = read(destination / name / "manifest.json")
        binding["brand"] = manifest["scope"]["brand"]
        require(scope.setdefault("algorithm", manifest["algorithm"]) == manifest["algorithm"])
        release["rankings"].append(binding)
    if "observations" in plan or "observations_sha256" in plan:
        source = Path(plan["observations"])
        require(plan["evidence"] and source.is_file() and not source.is_symlink())
        raw = source.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == plan["observations_sha256"])
        (destination / "observations.json").write_bytes(raw)
        release["observations_sha256"] = plan["observations_sha256"]
    require(all(current(slug) == expected for slug, expected in observed.items()))
    write(destination / "release.json", release)


def main():
    from tools.team_brain.team_mcp import connect_team

    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    plan = read(args.plan)
    config = read(Path(plan["brain"]) / "target.json")
    require(config["brain_id"] == plan["instance"])
    client = connect_team(f"http://127.0.0.1:{config['config']['mcp_port']}/mcp",
                          Path(plan["brain"]) / "team-writer.json", plan["instance"], plan["source"])

    def current(slug):
        page = client.call("get_page", slug=slug, source_id=plan["source"])
        require(page["slug"] == slug and page["source_id"] == plan["source"])
        return json.loads(page["compiled_truth"].strip().splitlines()[-1])

    export(plan, args.destination, current)


if __name__ == "__main__":
    main()
