"""Independent, offline readback of a pinned factory stage using its native checks."""
from importlib import import_module
from pathlib import Path
import sys

import intake
from category_flow import LAYERS, ORDERS, STAGES, store
from intake import identifier, read, require
from run import digest


def validate(i, module, cfg, path, report, files, workspace):
    def part(key):
        return read(path.with_name(key + ".json"), files[key])

    graph = part("graph") if "graph" in files else None
    keys = sorted(cfg["skus"])
    if i == 1:
        docs = [doc for doc in intake.verified_materials(Path(cfg["manifest"]), cfg["manifest_sha256"])
                if doc["identity"]["sku"] in keys]
        module.verify_review(graph, part("audit"))
        counts = module.verify(graph, iter(docs), report["scope"])
        require(counts.get("跨品牌"), "No cross-brand checks")
        return counts
    if i == 2:
        import need_checks
        documents, claims = module.materials(cfg, report["scope"])
        return need_checks.verify(graph, part("audit"), documents, claims, report["scope"])
    if i == 3:
        from chain_stages import HANDLERS
        data = module.chain_inputs.load(cfg)
        if "pilot" in cfg:
            ref = cfg["pilot"]
            pilot = read(Path(ref["path"]), ref["sha256"])
            source = Path(pilot["manifest"])
            data["value_seed"] = read(source.with_name("values.json"),
                                      read(source, pilot["sha256"])["files"]["values"])["plan"]
        counts = {}
        for k, (_, verify) in HANDLERS.items():
            node = part(k)
            counts[k] = verify(node, data)
            data[k] = node
        require(counts["chain"]["verified_trials"] == 2, "Missing chain check")
        return counts
    if i == 4:
        docs, claims, prior, _ = module.inputs(cfg, workspace)
        require(len(part("review")) == report["reviewed"], "Incomplete review")
        return module.verify(graph, docs, claims, prior, part("audit"))
    if i == 14:
        require(module.readback(path, digest(path), workspace) == graph, "Snapshot replay differs")
        return report["counts"]
    data = module.inputs(cfg, workspace)
    if i == 5:
        return module.field_verify.verify(graph, dict(data, audit=part("audit")))
    if i == 6:
        return module.peer_verify.verify(graph, data)
    if i == 7:
        return module.audit.verify(graph, dict(data, measures=part("measures")), part("votes"),
                                   part("benefits") if "benefits" in files else None)
    extra = {8: "votes", 10: "masks", 11: "reviews"}
    if i in extra:
        return module.audit.verify(graph, data, keys, part(extra[i]))
    require(i in (9, 12, 13), "Unknown verifier")
    return module.audit.verify(graph, data, keys)


def accept(plan, checksum, workspace):
    stage = plan.parent.name
    require(stage in STAGES, "Unknown order")
    i = int(stage[1:])
    module = import_module(ORDERS[i])
    cfg = read(plan, checksum)
    run = identifier(cfg["run_id"])
    path = plan.parent / LAYERS[i] / run / "manifest.json"
    pin = digest(path)
    report = read(path, pin)
    order = report["order"]
    proof = plan.parent / "independent.json"
    ack = workspace / (run + "-ack.json")
    require(module.program_hash() == cfg["program_sha256"] and order["action"] == cfg["action"] == module.ACTION
            and order["run_id"] == run and read(workspace / (run + "-order.json")) == order,
            "Unregistered candidate or changed code")
    if i == 0:
        require(read(ack) == intake.receipt(report, pin) and order == intake.prepare(plan, checksum).order
                and sum(1 for _ in intake.verified_materials(path, pin)) == order["count"],
                "Invalid input acknowledgement")
        store(proof, dict(manifest=str(path), sha256=pin, intake=order, ack_sha256=digest(ack)))
        return
    keys = set(cfg["skus"])
    require(read(ack) == dict(run_id=run, status="candidate", count=len(keys), manifest_sha256=pin)
            and report["status"] == "candidate" and order["count"] == len(cfg["skus"]) == len(keys)
            and keys == set(report["skus"]) and order.get("plan_sha256", checksum) == checksum
            and order["stage"] == ("pilot" if stage.startswith("p") else "full"), "Invalid stage receipt")
    root = plan.parents[2]
    population = read(root / "scope.json")
    require((keys == population.keys() if stage.startswith("f") else keys < population.keys())
            and len({population[k]["brand"] for k in keys}) > 1, "Incomplete or single-brand review")
    files = dict(report.get("files", {}))
    for k in ("graph", "audit", "review"):
        if k + "_sha256" in report:
            files[k] = report[k + "_sha256"]
    require(files and all(digest(path.with_name(identifier(k) + ".json")) == v for k, v in files.items()),
            "Candidate file changed")
    counts = validate(i, module, cfg, path, report, files, workspace)
    require(report["counts"] == counts and digest(path) == pin and digest(plan) == checksum,
            "Independent check disagrees")
    checks = (("common", "routes", "unique", "negative", "scope", "secondary") if i == 1 else
              module.STAGES if i == 3 else module.CHECKS)
    if i == 6:
        checks = tuple(checks) + ("ranking", "sparse", "reverse")
    store(proof, dict(decision="pass", reviewer="category_readback/" + digest(Path(__file__)),
                      manifest=str(path), sha256=pin, ack=str(ack), ack_sha256=digest(ack),
                      checks=dict.fromkeys(checks, True), validated_files=files, counts=counts))


if __name__ == "__main__":
    accept(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
