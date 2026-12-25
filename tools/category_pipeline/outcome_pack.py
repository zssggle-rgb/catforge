"""Rebuild an expert snapshot from sealed, independently checked changes. No activation."""
import argparse
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

import audit_purchase_pairs
import category_snapshot
import chain_inputs
import check_purchase_outcomes
from complete_purchase_reviews import complete, replay
import expert_pack
from intake import read, require
import purchase_outcomes
from recompute_evidence import Frozen, LAYERS
from run import digest, fingerprint, write_state
import snapshot_check
from snapshot_sources import Sources, limitations, recheck


def sources(frozen, build, audit):
    recheck(frozen.assets)
    base, checked = read(*build), read(*audit)
    require(checked["reconstructed"] == build[1] and set(base["checks"]) == LAYERS
            and all(r["source"] == frozen.pin and r["scope"] == frozen.scope and r["publishable"] is False
                    for r in (base, checked)), "重算和复核回执不匹配")
    for (path, _), record in ((build, base), (audit, checked)):
        for layer, sha in record["files"].items():
            require(digest(path.with_name(layer + ".json")) == sha, "封存图层摘要不符")
    assets, paths = dict(frozen.assets), {}
    for name, (layer, part) in expert_pack.PARTS.items():
        if name in LAYERS:
            (path, pin), record = (audit, checked) if name in ("basis", "emerging") else (build, base)
            paths[name] = path.with_name(name + ".json")
            assets[layer] = dict(manifest=str(path), sha256=pin, run=pin, program=record["program"],
                                 files={part: record["files"][name]})
        else:
            paths[name] = Path(assets[layer]["manifest"]).with_name(part + ".json")

    def load(name):
        layer, part = expert_pack.PARTS[name]
        g = read(paths[name], assets[layer]["files"][part])
        require(g["scope"] == frozen.scope, "重算图范围不符")
        return g

    docs = frozen.originals()
    roster, weekly = chain_inputs.metrics(frozen.plan("chain"), frozen.scope,
                                        {k: d["identity"] for k, d in docs.items()})
    data = Sources(frozen.scope, assets, load("basis"), load("emerging"), frozen.manifests["intake"],
                   roster, load("markets"), load("purposes"), load("peers"), load("facts"),
                   load("roles"), load("differences"), len(weekly), {k: limitations(d) for k, d in docs.items()})
    require(data.supply["source"]["basis"] == assets["basis"]["files"]["graph"]
            and data.basis["source"]["diff"] == assets["differences"]["files"]["graph"]
            and data.basis["source"]["grounding"] == assets["grounding"]["files"]["graph"], "上下游错版")
    return data, paths


def package(frozen, build, audit, observed, verdict, cache, extra, commit, target):
    require(re.fullmatch("[0-9a-f]{40}", commit) and not target.exists(), "需要准确提交及独立目录")
    evidence = read(*observed)
    result = read(*verdict)
    require(result["schema"] == "complete-purchase-review-v1" and result["source"] == observed[1]
            and evidence == audit_purchase_pairs.extract(frozen, build, audit), "读回与封存材料不符")
    model = result["model"]
    replayed = complete(evidence, replay(cache, model), replay(extra, model), result["size"])
    require(replayed == result["rows"], "封存复核无法复现")
    edges = purchase_outcomes.link(evidence, replayed)
    data, paths = sources(frozen, build, audit)
    counts = check_purchase_outcomes.verify(edges, evidence, replayed, data.basis)
    data.assets["outcomes"] = dict(sha256=verdict[1], program=digest(Path(purchase_outcomes.__file__)),
                                   run=observed[1], files={"projection": fingerprint(edges)})
    keys = sorted(data.basis["profiles"])
    graph = category_snapshot.build(data, keys)
    verified = snapshot_check.verify(graph, data, keys)
    require(graph["coverage"]["profiles"] == len(frozen.snapshot["products"])
            and verified["pairs"] == evidence["directions"], "完整清单与核查范围不匹配")
    graph["products"] = expert_pack.scope_products(graph, Path(data.assets["intake"]["manifest"]),
                                                   data.basis["profiles"])
    graph["assets"] = {k: {p: v for p, v in row.items() if p != "manifest"} for k, row in data.assets.items()}
    graph["outcomes"] = edges
    receipt = dict(snapshot=verified, outcomes=counts, scope=data.scope, edition=graph["edition"],
                   checks=[frozen.pin, build[1], audit[1], observed[1], verdict[1]], commit=commit,
                   checker=digest(Path(check_purchase_outcomes.__file__)))
    with TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp)
        write_state(stage / "acceptance.json", receipt)
        bundle = stage / "pack"
        bundle.mkdir()
        write_state(bundle / "snapshot.json", graph)
        for name, source in paths.items():
            require(not source.is_symlink(), "图层来源必须为文件")
            shutil.copyfile(source, bundle / (name + ".json"))
        report = expert_pack.Release(schema=expert_pack.SCHEMA, edition=graph["edition"], commit=commit,
            packager_sha256=digest(Path(__file__)), acceptance_sha256=digest(stage / "acceptance.json"),
            source_sha256=frozen.pin, files={f.name: digest(f) for f in sorted(bundle.iterdir())},
            **{k: data.scope[k] for k in ("category_code", "project_id", "version")})
        write_state(bundle / "manifest.json", report)
        pin = digest(bundle / "manifest.json")
        expert_pack.verify(bundle, pin)
        for f in bundle.iterdir():
            f.chmod(0o400)
        stage.rename(target)
    return pin, counts, verified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "build", "audit", "observed", "verdict"):
        parser.add_argument("--" + key, nargs=2, required=True, metavar=("FILE", "SHA256"))
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--extra", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pins = [(Path(p), h) for p, h in (args.source, args.build, args.audit, args.observed, args.verdict)]
    print(package(Frozen(*pins[0]), *pins[1:], args.cache, args.extra, args.commit, args.out))
