"""Independent, read-only audit of missed purchase reasons and questionable shared claims."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
from typing import NamedTuple

from check_evidence_scope import expected
from check_value_comparison import check_sources
from expert_pack import scope_products
from intake import read, require
from purpose_use import _labels, _negative
from recompute_evidence import Frozen
from run import digest, write_state


class Witness(NamedTuple):
    reason: str
    point: str
    ref: str
    evidence: str
    quote: str


def index(sku, profile, needs, proof):
    """Start with the independent intake oracle, including reasons outside all battlefields."""
    require(proof.sku == sku and proof.source == profile["source_sha256"], "跨款或跨期")
    result = defaultdict(lambda: defaultdict(set))
    for (h, local, point, ref), (source, text) in proof.paths.items():
        if h not in proof.intact_reasons or profile["reasons"][h]["role"] not in ("核心", "重要"):
            continue
        rid = sku + "/" + local
        standard = profile["standards"][rid]
        question = needs["questions"][rid]
        raw = profile["passages"][ref]
        require((source, text) == (raw["evidence_id"], raw["text"]) and
                question["source"]["compare"] == standard["compare"], "原文或选择标准串款")
        if rid in profile["reasons"][h]["standards"] and ref in standard["refs"]:
            for key in question["codes"]["standards"]:
                result[h][key].add(Witness(h, point, ref, source, text))
    return result


def covered(pair, h):
    row = pair["reasons"][h]
    return bool(row["routes"] or row["benefits"] or row["prior"] or
                any(c["label"] in ("D", "P") and any(x["reason"] == h for x in c["left"])
                    for c in pair.get("choices", {}).values()))


def gaps(pair, lhs, rhs, priority, other, trials):
    """Join one reason pair once, independent of opponent rank and other covered reasons."""
    blocked = {other["passages"][r]["slot"] for h, v in pair["reasons"].items()
               if v["inherited"] == "撤回" for r in pair["readings"][h]["review"]}
    for h in sorted(priority & lhs.keys() & pair["reasons"].keys()):
        guide = pair["readings"][h]
        if covered(pair, h) or pair["reasons"][h]["inherited"] in ("撤回", "待核"):
            continue
        if guide["basis"] not in ("unknown", "claim", "topic", "configuration"):
            continue
        for j, standards in sorted(rhs.items()):
            common, left, right = [], set(), set()
            focus = False
            for code in sorted(lhs[h].keys() & standards.keys()):
                valid = {w for w in standards[code] if w.ref not in guide["review"]
                         and other["passages"][w.ref]["slot"] not in blocked}
                if not valid:
                    continue
                first = lhs[h][code]
                aa, bb = {w.ref for w in first}, {w.ref for w in valid}
                claim = any(bb.intersection(refs) for refs in guide["claims"].values())
                echo = any(a in aa and b in bb for a, b, _ in trials[h].get("echoes", ()))
                focus |= claim and echo
                common.append(code)
                left.update(first)
                right.update(valid)
            if common:
                yield h, j, common, focus, sorted(left), sorted(right)


def observe(frozen, profiles, docs, axes, pairs):
    from catforge_gtm.category_projection import _materials
    from catforge_gtm.decision_evidence import project_sources
    from catforge_gtm.evidence_scope import bind
    from catforge_gtm.purchase_context import purchase_context

    asset = Path(frozen.assets["intake"]["manifest"])
    meta = scope_products(frozen.snapshot, asset, profiles)
    facts = Path(frozen.plan("chain")["facts"])
    dictionary = read(facts.parents[1] / "field-dictionary.json", frozen.scope["dictionary_sha256"])
    products = {}
    for sku, profile in profiles.items():
        row = meta[sku]
        sources = project_sources(sku, profile, row, axes, tuple(_materials(profile, dictionary["source_table"])),
                                  dictionary["fields"])
        context = purchase_context(sku, profile, row, sources)
        product = dict(sku=sku, sources=[x.model_dump(mode="json") for x in sources],
                       purchase=context.model_dump(mode="json") if context else None)
        check_sources(product, bind(profile, row), docs[sku], dictionary["fields"], axes)
        products[sku] = product
    command = ["node", str(Path(__file__).with_name("observe_purchase_pairs.mjs"))]
    result = subprocess.run(command, input=json.dumps(dict(products=products, axes=axes, pairs=pairs),
                            ensure_ascii=False), capture_output=True, text=True, check=True, timeout=180)
    limits = {}
    for sku, p in profiles.items():
        fields = _labels(docs[sku]["groups"]["facts"]["value"], dictionary["fields"])
        limits[sku] = dict(spec=p["market"].get("spec"), position=(p.get("position") or {}).get("text"),
                           denied={k: v for k, v in fields.items() if _negative(v[1])})
    return json.loads(result.stdout), limits


def evidence(profile, ref):
    row = profile["passages"][ref]
    source = profile["sources"][row["slot"]]
    require(row["evidence_id"] == source["evidence_id"] and row["text"] and
            any(row["text"] in (source.get(k) or "") for k in ("title", "description")), "引文与原栏不符")
    return dict(ref=ref, source=row["evidence_id"], text=row["text"],
                heading=source.get("title"), context=source.get("description"))


def example(profile, full, code, needs):
    parent, ref = full.rsplit("/", 1)
    quote = evidence(profile, ref)
    require(parent == quote["source"], "专家引文定位错位")
    codes = {key for r, std in profile["standards"].items() if ref in std["refs"] and code in std["codes"]
             for key in needs["questions"][r]["codes"]["standards"]}
    return quote, codes


def discover(frozen, basis, peers, comparison):
    docs, needs = frozen.originals(), frozen.load("needs")
    profiles, directions = basis["profiles"], basis["comparisons"]
    main = peers["tracking"]["main"]
    require(profiles.keys() == directions.keys() == main.keys() == docs.keys() == comparison["products"].keys()
            and needs["scope"] == frozen.scope, "名单或范围不符")
    catalog = needs["catalogue"]["standards"]
    candidates, assertions, indexes, priorities = [], [], {}, {}
    for s, p in sorted(profiles.items()):
        proof = expected(docs[s], p["conflicts"])
        indexes[s] = index(s, p, needs, proof)
        priorities[s] = proof.priority
        require([v["sku"] for v in main[s]] == sorted(directions[s], key=lambda t: directions[s][t]["relation"]["rank"])
                and sorted(p["relation"]["rank"] for p in directions[s].values()) == list(range(1, len(main[s])+1)),
                "有向主榜缺项或排序错位")
    pairs = [(s, t) for s in sorted(directions) for t in sorted(directions[s])]
    observed, limits = observe(frozen, profiles, docs, basis["catalogue"], pairs)
    require([(x["s"], x["t"]) for x in observed["results"]] == pairs, "专家回放少对或串款")
    for item in observed["results"]:
        s, t = item["s"], item["t"]
        pair = directions[s][t]
        rank = pair["relation"]["rank"]
        trials = {h: v["trials"][t] for h, v in comparison["products"][s]["reasons"].items()}
        for h, j, keys, focus, a, b in gaps(pair, indexes[s], indexes[t], priorities[s], profiles[t], trials):
            hints = any([x.point, y.point] in item["hints"] for x in a for y in b)
            visible = h in observed["reasons"][s] and j in observed["reasons"][t]
            quotes = [[evidence(profiles[k], ref) for ref in sorted({x.ref for x in side})]
                      for k, side in ((s, a), (t, b))]
            candidates.append(dict(key=[s, h, t, j], rank=rank, focus=focus, visible=visible, hinted=hints,
                                   reasons=[profiles[s]["reasons"][h]["text"], profiles[t]["reasons"][j]["text"]],
                                   questions=[catalog[key]["name"] for key in keys], quotes=quotes))
        for shared in item["shared"]:
            code = shared["code"]
            (a, x), (b, y) = [example(profiles[k], ref, code, needs)
                              for k, ref in zip((s, t), shared["refs"], strict=True)]
            assertions.append(dict(key=[s, code, t], rank=rank, aligned=bool(x & y),
                                   questions=[basis["catalogue"][code]], quotes=[[a], [b]]))
    return dict(products=len(docs), directions=len(pairs), limits=limits, gaps=candidates, shared=assertions)


def extract(frozen, build, audit):
    path, pin = build
    report, sha = audit
    base, checked = read(path, pin), read(report, sha)
    require(pin and sha and checked["reconstructed"] == pin and
            all(r["source"] == frozen.pin and r["scope"] == frozen.scope and r["publishable"] is False
                for r in (base, checked)), "跨版验收或缺少凭据")

    def layer(key):
        parent, record = (report, checked) if key == "basis" else (path, base)
        mark = record["files"][key]
        require(mark, "缺少图层凭据")
        graph = read(parent.with_name(key + ".json"), mark)
        require(graph["scope"] == frozen.scope, "图层范围不符")
        return graph

    output = discover(frozen, layer("basis"), layer("peers"), layer("comparisons"))
    return dict(schema="purchase-pair-audit-v3", scope=frozen.scope, publishable=False,
                sources=[frozen.pin, pin, sha], program=digest(Path(__file__)),
                reader=digest(Path(__file__).with_name("observe_purchase_pairs.mjs")), **output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "build", "audit"):
        parser.add_argument("--" + key, nargs=2, required=True, metavar=("FILE", "SHA256"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False)
    archive = Frozen(Path(args.source[0]), args.source[1])
    result = extract(archive, (Path(args.build[0]), args.build[1]), (Path(args.audit[0]), args.audit[1]))
    file = args.out / "observed.json"
    write_state(file, result)
    print(digest(file), result["products"], result["directions"], len(result["gaps"]),
          sum(c["focus"] for c in result["gaps"]), Counter(x["aligned"] for x in result["shared"]))
