"""Run as the existing graph publisher. Export only verified, immutable inputs for the reader."""

import argparse
import hashlib
import json
import re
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
    metric_release: NotRequired[str]
    metric_release_sha256: NotRequired[str]
    monitor_only: NotRequired[bool]
    supplemental_own: NotRequired[list[str]]
    supplemental_pool_own: NotRequired[list[str]]
    promoted_candidates: NotRequired[list[str]]
    supplemental_competitors: NotRequired[list[str]]
    expert_members: NotRequired[dict[str, list[str]]]
    own_choices: NotRequired[str]
    own_choices_sha256: NotRequired[str]


def read(path):
    return json.loads(Path(path).read_bytes())


def require(ok):
    if not ok:
        raise ValueError("图入口、回执、实例或授权范围已变化，停止发布")


def initial_grant(plan: Plan, access: dict) -> dict:
    """Replay approved role changes without expanding the sealed original universe."""
    changes = plan.get("promoted_candidates", [])
    own, peers = set(access["anchors"]), set(access["candidates"])
    require(isinstance(changes, list) and all(isinstance(k, str) and k for k in changes)
            and sorted(set(changes)) == changes and set(changes) <= peers and not own & peers)
    if changes:
        require(plan.get("metric_release") and plan.get("own_choices") and not plan.get("monitor_only"))
    return dict(own=sorted(own | set(changes)), competitors=sorted(peers - set(changes)),
                evidence=plan["evidence"])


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


def add_manufacturer_claims(rows, nodes, selected, catalog, expert=frozenset()):
    """Project the named additions, never the entire graph's eligible roster."""
    pending = set()
    linked = set()
    for node in nodes:
        data = node["data"]
        sku = data.get("sku")
        if sku not in selected:
            continue
        if node["kind"] == "availability" and data["product"] == "manufacturer_only":
            require((rows[sku]["own"] or sku in expert) and sku not in catalog)
            pending.add(sku)
        if node["kind"] == "availability" and data["product"] == "linked":
            require(sku in catalog)
            pending.add(sku)
        if node["kind"] == "profile" and sku in catalog:
            require(data["catalog"] == catalog[sku] and sku not in linked)
            linked.add(sku)
            rows[sku]["profile"] = dict(**catalog[sku], attributes=rows[sku].pop("_parameters", {}))
        if node["kind"] == "parameter" and sku in catalog:
            field = data["field"]
            require(node["id"] == f"parameter:{sku}:P.{field}" and data["raw"] is not None)
            dest = (rows[sku]["profile"]["attributes"] if "profile" in rows[sku]
                    else rows[sku].setdefault("_parameters", {}))
            require(field not in dest)
            dest[field] = str(data["raw"])
        if node["kind"] == "source_claim":
            require(data["status"] == "manufacturer_source" and data["semantic_approval"] is False
                    and node["id"] == "source_claim:" + data["evidence_id"])
            rows[sku].setdefault("claims", []).append({k: data[k] for k in
                ("slot", "title", "description", "tag", "row_id", "period", "evidence_id")})
    require(pending == selected and linked == selected.intersection(catalog)
            and all(rows[sku].get("claims") for sku in selected))


def export_bands(node, destination, release, batch):
    """Bind the metric graph's definition without changing the weekly file used by own choices."""
    data, scope = node["data"], release["scope"]
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    require(node["id"] == "band_basis:" + hashlib.sha256(canonical).hexdigest()
            and node["batch_id"] == batch and node["project_id"] == scope["project_id"]
            and node["category_code"] == scope["category_code"] and data["period"] == scope["period"]
            and data["facts"] == scope["fact_manifest_hash"]
            and data["battle"] == release["knowledge"]["battlefield"]["manifest_sha256"]
            and "market_bands_sha256" not in release)
    path = destination / "market-bands.json"
    write(path, data)
    release["market_bands_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()


def export_weekly(plan, destination, grant, purchase_manifest, release):
    """Only the authorized subset of the published G2 ledger crosses into the service."""
    pointer = Path(plan["metric_release"])
    seal = pointer.resolve(strict=True)
    raw = seal.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(digest == plan["metric_release_sha256"] and grant["evidence"])
    info = json.loads(raw)
    require(info["status"] == "verified" and info["purpose"] == "metric_graph_release"
            and info["project_id"] == plan["project"] and info["category_code"] == plan["category"]
            and info["instance"] == plan["instance"] and info["source_id"] == plan["source"])
    directory = info["publication"]["metrics"]

    def checked(name):
        path = (seal.parent / directory / name).resolve(strict=True)
        require(path.is_relative_to(seal.parent))
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        require(sha == info["files"][f"{directory}/{name}"])
        if name != "manifest.json":
            require(sha == manifest["files"][name])
        return data

    manifest = json.loads(checked("manifest.json"))
    require(manifest["batch_id"] == info["version"]
            and all(manifest[k] == info[k] for k in ("project_id", "category_code", "weeks", "input_sha256"))
            and manifest["weekly"] == info["metrics"]["weekly"])
    allowed = set(grant["own"]) | set(grant["competitors"])
    roster = []
    pooled = "pool" in manifest
    rule = manifest.get("pool", {}).get("scope_rule", "monitored")
    require(rule in ("monitored", "own_or_in_pool"))
    supplement = plan.get("supplemental_own", [])
    require(isinstance(supplement, list) and len(set(supplement)) == len(supplement))
    selected = set(supplement)
    additions = plan.get("supplemental_competitors", [])
    require(isinstance(additions, list) and all(isinstance(x, str) and x.strip() for x in additions)
            and len(set(additions)) == len(additions))
    competitors = set(additions)
    transfers = plan.get("supplemental_pool_own", [])
    require(isinstance(transfers, list) and all(isinstance(x, str) and x.strip() for x in transfers)
            and len(set(transfers)) == len(transfers))
    moved = set(transfers)
    if moved:
        require(pooled and rule == "own_or_in_pool" and plan.get("own_choices")
                and not plan.get("monitor_only") and moved.isdisjoint(allowed | selected | competitors)
                and moved <= manifest["pool"].get("catalog", {}).keys())
        grant["own"] = sorted(set(grant["own"]) | moved)
        allowed.update(moved)
    if competitors:
        require(pooled and rule == "own_or_in_pool" and competitors.isdisjoint(allowed | selected)
                and competitors <= manifest["pool"].get("catalog", {}).keys())
        grant["competitors"] = sorted(set(grant["competitors"]) | competitors)
        allowed.update(competitors)
    if selected:
        require(pooled and rule == "own_or_in_pool" and selected.isdisjoint(allowed)
                and not plan.get("monitor_only"))
        grant["own"] = sorted(set(grant["own"]) | selected)
        allowed.update(selected)
    require(not plan.get("monitor_only") or pooled)
    expert = plan.get("expert_members", {})
    members = set()
    if expert:
        require(pooled and rule == "own_or_in_pool" and plan.get("own_choices")
                and not plan.get("monitor_only") and set(expert) == {"own", "competitors"})
        for kind in ("own", "competitors"):
            items = expert[kind]
            require(isinstance(items, list) and items == sorted(set(items)) and set(items).isdisjoint(allowed))
            grant[kind] = sorted(set(grant[kind]) | set(items))
            allowed.update(items)
            members.update(items)
        require(members and members.isdisjoint(manifest["pool"].get("catalog", {})))
        release["expert_members"] = sorted(members)
    pool_has_own = False
    for row in map(json.loads, checked("roster.jsonl").splitlines()):
        if pooled:
            require(type(row["own"]) is bool and type(row["in_pool"]) is bool
                    and (row["in_pool"] or (rule == "own_or_in_pool" and row["own"])))
            pool_has_own |= row["own"] is True
        if row["model_code"] in allowed:
            require(row["status"] == "matched" and row["category_code"] == plan["category"]
                    and row["project_id"] == plan["project"])
            require(row["own"] is (row["model_code"] in grant["own"]))
            item = {k: row[k] for k in ("model_code", "own", "brand_name", "model_name")}
            if pooled:
                item["in_pool"] = row["in_pool"]
            roster.append(item)
    if pooled:
        # The graph is an additional restriction, never an access grant.
        require(manifest["purchase_manifest"] == purchase_manifest)
        allowed = {r["model_code"] for r in roster}
        original = set(plan.get("promoted_candidates", []))
        require(len(roster) == len(allowed) and (selected | competitors | moved | members | original) <= allowed)
        require(all(r["in_pool"] and r["own"] for r in roster if r["model_code"] in original))
        for key in ("own", "competitors"):
            grant[key] = sorted(allowed.intersection(grant[key]))
        if plan.get("monitor_only") is True:
            require(not grant["own"] and not pool_has_own and grant["competitors"])
            grant["monitor_only"] = True
        else:
            require(grant["own"] and grant["competitors"])
        pairs = []
        graph_nodes = checked("nodes.jsonl")
        if selected or competitors or moved or members:
            by_code = {r["model_code"]: r for r in roster}
            require(not any(by_code[k]["in_pool"] for k in selected))
            require(all(by_code[k]["in_pool"] and not by_code[k]["own"] for k in competitors))
            require(all(by_code[k]["in_pool"] and by_code[k]["own"] for k in moved))
            add_manufacturer_claims(by_code, map(json.loads, graph_nodes.splitlines()),
                                    selected | competitors | moved | members, manifest["pool"].get("catalog", {}), members)
        allowed_pairs = allowed - selected - competitors - moved - members
        battlefield = release.get("knowledge", {}).get("battlefield")
        for node in map(json.loads, graph_nodes.splitlines()):
            if node["kind"] == "band_basis" and battlefield and not plan.get("monitor_only"):
                export_bands(node, destination, release, info["version"])
            if node["kind"] == "choice":
                pair = [node["data"][key] for key in ("anchor", "peer")]
                if set(pair) <= allowed_pairs and len(set(pair) & set(grant["own"])) == 1:
                    pairs.append(pair)
        require(len(pairs) == len(set(map(tuple, pairs))))
    nodes = checked("weekly.jsonl").splitlines()
    require(len(nodes) == manifest["weekly"]["groups"])
    edition = dict(version=info["version"], weeks=info["weeks"], release_sha256=digest,
                   weekly_sha256=manifest["files"]["weekly.jsonl"], input_sha256=info["input_sha256"])
    target = destination / "metric-weekly.json"
    write(target, dict(edition=edition, roster=roster, **({"pool_pairs": pairs} if pooled else {}),
                       nodes=[n for n in map(json.loads, nodes) if n["data"]["model_code"] in allowed]))
    require(pointer.resolve(strict=True) == seal and pointer.read_bytes() == raw)
    return hashlib.sha256(target.read_bytes()).hexdigest()


def export_own_choices(plan, destination, release):
    pointer = Path(plan["own_choices"])
    index = pointer.resolve(strict=True)
    raw = index.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == plan["own_choices_sha256"])
    manifest = json.loads(raw)
    code = plan["category"]
    data = (index.parent / (code + ".json")).read_bytes()
    expected = manifest["categories"][code]
    require(hashlib.sha256(data).hexdigest() == expected)
    graph = json.loads(data)
    if "peer_increment" in graph:
        extra = graph["peer_increment"]
        encoded = json.dumps(extra, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        require(manifest["peer_hashes"][code] == hashlib.sha256(encoded.encode()).hexdigest()
                and extra["approval"] == manifest["peer_approval"] and extra["approval"]["decision"] == "approved"
                and extra["scope"] == graph["scope"] and extra["schema"] == "peer-purchase-v1"
                and set(extra["index"]["outgoing"]) == set(plan.get("supplemental_competitors", []))
                | set(plan.get("supplemental_pool_own", [])))
    else:
        require(code not in manifest.get("peer_hashes", {}) and not plan.get("supplemental_pool_own"))
    require(graph["schema"] == "own-purchase-v1" and graph["status"] == manifest["status"] == "approved"
            and graph["approval"] == manifest["approval"] and graph["approval"]["decision"] == "approved"
            and graph["scope"]["category_code"] == code and graph["program"] == manifest["program"]
            and graph["metric_sha256"] == release["metric_weekly_sha256"]
            and graph["metric_release_sha256"] == plan["metric_release_sha256"]
            and graph["choice_sha256"] == hashlib.sha256((destination / "choice/review.json").read_bytes()).hexdigest()
            and index == pointer.resolve(strict=True) and raw == index.read_bytes())
    (destination / "own-choices.json").write_bytes(data)
    return expected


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
    grant = initial_grant(plan, access)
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
    if "metric_release" in plan or "metric_release_sha256" in plan:
        release["metric_weekly_sha256"] = export_weekly(plan, destination, grant, choice["manifest_sha256"], release)
    if plan.get("supplemental_own"):
        require("metric_weekly_sha256" in release)
        release["supplemental_own"] = sorted(plan["supplemental_own"])
    if plan.get("supplemental_pool_own"):
        require("metric_weekly_sha256" in release and plan.get("own_choices"))
        release["supplemental_pool_own"] = sorted(plan["supplemental_pool_own"])
    if plan.get("supplemental_competitors"):
        require("metric_weekly_sha256" in release)
        release["supplemental_competitors"] = sorted(plan["supplemental_competitors"])
    if "own_choices" in plan or "own_choices_sha256" in plan:
        release["own_choices_sha256"] = export_own_choices(plan, destination, release)
    require(all(current(slug) == expected for slug, expected in observed.items()))
    write(destination / "release.json", release)


def export_collection(plan, destination, connect):
    """One configured principal, independent immutable releases, no user-supplied paths."""
    extra = plan.get("additional_categories", [])
    require(isinstance(extra, list) and not plan.get("monitor_only"))
    publish = [plan, *extra]
    codes = set()
    for item in publish:
        code = item["category"]
        require(re.fullmatch("[A-Z][A-Z_]{0,63}", code) and code not in codes
                and (item["project"], item["source"]) == (plan["project"], plan["source"]))
        require(item is plan or "additional_categories" not in item)
        require(item.get("own_choices_sha256") == plan.get("own_choices_sha256"))
        if extra:
            require(item.get("metric_release_sha256") and item["evidence"] is True)
        codes.add(code)
    export(plan, destination, connect(plan))
    if not extra:
        return
    digests = {}
    for item in extra:
        path = destination / item["category"]
        path.mkdir()
        export(item, path, connect(item))
        digests[item["category"]] = hashlib.sha256((path / "release.json").read_bytes()).hexdigest()
    root = destination / "release.json"
    value = dict(read(root), category_releases=digests)
    staged = destination / "collection.json"
    write(staged, value)
    staged.replace(root)


def connect_plan(plan):
    from tools.team_brain.team_mcp import connect_team
    config = read(Path(plan["brain"]) / "target.json")
    require(config["brain_id"] == plan["instance"])
    client = connect_team(f"http://127.0.0.1:{config['config']['mcp_port']}/mcp",
                          Path(plan["brain"]) / "team-writer.json", plan["instance"], plan["source"])

    def current(slug):
        page = client.call("get_page", slug=slug, source_id=plan["source"])
        require(page["slug"] == slug and page["source_id"] == plan["source"])
        return json.loads(page["compiled_truth"].strip().splitlines()[-1])

    return current


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("plan", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    export_collection(read(args.plan), args.destination, connect_plan)


if __name__ == "__main__":
    main()
