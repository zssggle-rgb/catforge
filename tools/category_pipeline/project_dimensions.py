"""Seal structured SKU decisions using the existing review and graph programs."""

import argparse
import json
from pathlib import Path

from graph_stage import run as publish
from run import digest, fingerprint, write_state
from stages import run_json

DIMENSIONS = {"audiences": "audience", "scenes": "scene", "tasks": "task", "criteria": "criterion"}


def read(path):
    return json.loads(path.read_bytes())


def translate(dimension, selected, reason):
    if dimension == "audiences":
        return sorted(selected)
    if dimension == "scenes":
        return dict(groups={code:dict(paths=paths,reason=reason) for code,paths in selected.items()}, reason=reason)
    if dimension == "tasks":
        supported = {code: ids for code, ids in selected.items() if ids} if len(selected) > 1 else selected
        return dict(groups={code:dict(points=ids,reason=reason) for code,ids in supported.items()}, reason=reason, gap=reason)
    return dict(groups=selected,reasons=dict.fromkeys(selected,reason),reason=reason)


def run(dimension, work, profile_path, shared):
    shared = shared.copy()
    predecessors = shared.pop("predecessors", {})
    profile = read(profile_path)
    edition = shared["edition"]
    earlier = list(DIMENSIONS)[:list(DIMENSIONS).index(dimension)]
    previous = {key:work/f"{key}-reviews"/edition for key in earlier}
    unit = DIMENSIONS[dimension]
    review_root = work / f"{dimension}-reviews"
    options = dict(profiles=str(work / profile["output"]), output=str(review_root), edition=edition,
                   decisions=str(work / f"{dimension}-decisions.json"))
    for parent, folder in previous.items():
        options[parent] = str(folder)
        options[f"approved_{parent}_sha256"] = digest(folder / "核对.json")

    # Always prepare from the reviewed upstream tables and translate only their IDs.
    decision_manifest = read(work / "semantic-verify.json")
    binding = work / f"{dimension}-review-bind.json"
    write_state(binding, options)
    script = f"tools/{unit}_groups/{dimension}.py"
    args = ["--config", profile_path, "--bindings", binding]
    prepared = run_json(script, "prepare", *args)
    template_dir = Path(prepared.get("directory") or review_root / "inputs" / prepared["source_sha256"])
    template = read(next(template_dir.glob("*工作单模板.json")))
    rows = template["members" if dimension == "audiences" else "decisions"]
    if rows.keys() != decision_manifest["decisions"].keys():
        raise ValueError("Semantic decisions and native work order differ")
    active = set()
    for sku, members in rows.items():
        file = work / "semantic" / f"{sku}.json"
        if digest(file) != decision_manifest["decisions"][sku]:
            raise ValueError(f"Changed semantic decision for {sku}")
        choices = read(file)["result"][dimension]
        for key in members:
            identity = key
            if dimension == "criteria":
                q, c, n = json.loads(key)
                identity = f"{q or '~'}/{c}/{n}"
            selected, reason = choices[identity]
            value = translate(dimension,selected,reason)
            members[key] = value
            active.update(value if dimension == "audiences" else value["groups"])
            if dimension == "audiences":
                for code, paths in selected.items():
                    for path in paths:
                        template["path_reviews"][f"{sku}/{key}/{code}/{path}"] = {"include": True, "reason": reason}

    base = read(work / "semantic-catalogues.json")["catalogues"][dimension]
    groups = [dict(g) for g in base if g["code"] in active]
    if not groups:
        raise ValueError(f"No evidenced category in {dimension}")
    if dimension == "audiences":
        for group in groups:
            # Only the reviewed paths above support a positioning relationship.
            group.update(criterion=r"(?!)",point=r"(?!)")
    catalog = {k:profile[k] for k in ("category_code","project_id")}
    catalog.update(version=edition, groups=groups)
    catalog_path = work / f"{dimension}-catalogue.json"
    write_state(catalog_path, catalog)
    profile[f"common_{dimension}"] = str(catalog_path)
    scoped_profile = work / f"{dimension}-profile-config.json"
    write_state(scoped_profile, profile)
    template["catalogue_sha256"] = fingerprint(catalog)
    write_state(Path(options["decisions"]), template)
    args[1] = scoped_profile
    run_json(script, "review", *args)

    publish_binding = work / f"{dimension}-graph-bind.json"
    review = review_root / edition
    bindings = dict(shared, review=str(review), approved_review_sha256=digest(review / "核对.json"),
                    parsed_package=read(work/"parsed-verify.json")["package"])
    if dimension in predecessors:
        bindings["previous"] = predecessors[dimension]
    for parent in earlier:
        bindings[f"{DIMENSIONS[parent]}_package"] = read(work / f"{parent}-verify.json")["package"]
    write_state(publish_binding, bindings)
    return publish(Path(f"tools/{unit}_graph/{unit}_graph.py"),scoped_profile,publish_binding,work/f"{dimension}-verify.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dimension",choices=DIMENSIONS)
    for name in ("workspace", "profiles", "options"):
        parser.add_argument(name,type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.dimension,args.workspace,args.profiles,read(args.options)),ensure_ascii=False))
