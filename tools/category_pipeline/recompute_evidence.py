"""Isolated, non-publishable scope sensitivity run on a signed factory snapshot."""
import argparse
from pathlib import Path

import chain_inputs
from check_evidence_scope import expected
import driver_basis
import driver_basis_check
import evidence_scope
import field_audit
import field_markets
import field_order
import peer_links
import peer_verify
import reason_challenge
import reason_comparison
import reason_order
import role_core
import role_core_check
import role_core_order
import role_diff
import role_diff_check
import role_emerging_check
import role_emerging_order
import role_evidence
import role_evidence_check
import role_facts
import role_facts_check
import value_facets
from intake import identifier, read, require
from run import digest, fingerprint, write_state

LAYERS = {"purposes", "peers", "grounding", "comparisons", "facts", "roles",
          "differences", "basis", "emerging"}


class Frozen:
    """Resolve only files referenced by the caller's immutable receipt."""

    def __init__(self, path, pin):
        require(bool(pin), "必须提供来源摘要")
        self.snapshot = read(path, pin)
        self.assets = self.snapshot["assets"]
        self.scope = self.snapshot["scope"]
        self.manifests = {k: read(Path(v["manifest"]), v["sha256"]) for k, v in self.assets.items()}
        self.pin = pin

    def plan(self, layer):
        head = Path(self.assets[layer]["manifest"])
        return read(head.parents[2] / "plan.json", self.manifests[layer]["order"]["plan_sha256"])

    def load(self, layer, part="graph"):
        asset = self.assets[layer]
        report = self.manifests[layer]
        sha = report.get("files", {}).get(part)
        if part == "graph":
            sha = sha or report["graph_sha256"]
            require(asset["files"][part] == sha, "上游图摘要不一致")
        require(bool(sha), "缺少上游文件摘要")
        return read(Path(asset["manifest"]).with_name(part + ".json"), sha)

    def originals(self):
        root = Path(self.assets["intake"]["manifest"]).parent
        rows = self.manifests["intake"]["accepted"]
        require(rows.keys() == self.snapshot["products"].keys(), "接入名单不符")
        docs = {s: read(root / ("sku-" + identifier(s) + ".json"), row["sha256"]) for s, row in rows.items()}
        for s, doc in docs.items():
            require(doc["identity"]["sku"] == s and doc["source_sha256"] == self.snapshot["products"][s]["source"]
                    and all(doc["identity"].get(k) == v for k, v in self.scope.items()), "跨款或混版")
        return docs


class Candidate:
    def __init__(self, frozen, root, use_audit=None):
        self.root = root
        self.use_audit = use_audit
        root.mkdir(exist_ok=False)
        self.frozen = frozen
        self.files = {}
        self.checks = {}

    def save(self, name, graph, counts=None):
        require(name not in self.files and name in LAYERS | {"votes", "reviews", "masks"}, "重复或未登记的产物")
        path = self.root / (name + ".json")
        if counts is not None:
            require(graph["scope"] == self.frozen.scope and graph["review_status"] == "candidate", "图层越界")
            # Counter keys can be encountered in a different order across processes.
            self.checks[name] = dict(sorted(counts.items()))
        write_state(path, graph)
        self.files[name] = digest(path)
        print(name, self.files[name][:12], flush=True)
        return self.files[name]

    def finish(self):
        require(self.checks.keys() == LAYERS and self.files.keys() == LAYERS | {"votes", "reviews", "masks"},
                "图层或独立检查未完成")
        for name, sha in self.files.items():
            require(digest(self.root / (name + ".json")) == sha, "验收后产物发生变化")
        write_state(self.root / "isolated.json", dict(schema="scope-recompute-qa-v1",
            source=self.frozen.pin, scope=self.frozen.scope, files=self.files, checks=self.checks,
            program=digest(Path(__file__)), publishable=False,
            use_pins=list(self.use_audit[1:]) if self.use_audit else None))


def _use_fields(scope, dictionary):
    require(scope.get("dictionary_sha256"), "缺用途字典摘要")
    fields = read(dictionary, scope["dictionary_sha256"])
    require(all(fields[k] == scope[k] for k in ("category_code", "project_id", "version")),
            "用途字典错版")
    return fields["fields"]


def _original_inputs(data, market, dictionary):
    """New snapshots already used scoped evidence and signed purpose decisions."""
    if "uses" in data["audit"]:
        fields = _use_fields(data["scope"], dictionary)
        data.update(field_order.evidence_inputs(data["docs"], data["comparison"], market),
                    use_fields=fields)


def apply_use_audit(data, pins, dictionary):
    """Replay only the new use decisions. Do not replace votes, topics or recoveries."""
    path, sha, expected = pins
    require(sha and expected and data["scope"].get("dictionary_sha256"), "缺用途或字典摘要")
    sealed = read(Path(path), sha)
    added = {"uses", "requirements", "uses_sha256"}
    require(added <= sealed.keys() and {k: v for k, v in sealed.items() if k not in added} == data["audit"],
            "封存用途审核与原战场依据不一致")
    data.update(audit=sealed, use_fields=_use_fields(data["scope"], dictionary))


def membership(frozen, out):
    docs = frozen.originals()
    base = frozen.plan("chain")
    config, scope = base["config"], frozen.scope
    market = config["market"]
    keys = sorted(docs)
    roster, weekly = chain_inputs.metrics(base, scope, {s: d["identity"] for s, d in docs.items()})
    values, markets = (frozen.load("chain", key) for key in ("values", "markets"))
    comp = frozen.load("comparison")
    audit = frozen.load("purposes", "audit")
    policy = frozen.plan("peers")
    require(values["sources"].keys() == docs.keys() == comp["products"].keys() and
            set(keys) == set(policy["skus"]) and markets["members"].keys() == roster.keys(), "范围不一致")
    data = dict(scope=scope, docs=docs, comparison=comp, markets=markets, values=values,
                audit=audit, pin=frozen.assets["comparison"]["sha256"])
    dictionary = Path(base["facts"]).parents[1] / "field-dictionary.json"
    _original_inputs(data, market, dictionary)
    old = field_markets.project(data, audit["topics"], audit["votes"])
    field_audit.verify(old, data)
    require(old == frozen.load("purposes"), "原战场无法复现")
    ranking = dict(scope=scope, skus=keys, markets=markets, purposes=old,
                   comparison=data["comparison"], docs=data["docs"],
                   config=config, pin=frozen.assets["purposes"]["sha256"], weekly=weekly,
                   roster=roster, facets=policy["facets"], tracking=policy["tracking"])
    peers = peer_links.generate(ranking, None, 1)
    peer_verify.verify(peers, ranking)
    require(peers == frozen.load("peers"), "原竞品无法复现")
    del old, peers
    print("original fields and ranks reproduced", len(keys), len(roster), len(weekly), flush=True)
    project_evidence(data, market)
    if out.use_audit:
        apply_use_audit(data, out.use_audit, dictionary)
    fields = field_markets.project(data, audit["topics"], audit["votes"])
    pin = out.save("purposes", fields, field_audit.verify(fields, data))
    require(not out.use_audit or pin == out.use_audit[2], "用途图与预验收图不符")
    ranking.update(purposes=fields, docs=data["docs"], comparison=data["comparison"], pin=pin)
    peers = peer_links.generate(ranking, None, 1)
    out.save("peers", peers, peer_verify.verify(peers, ranking))
    return grounding(frozen, out, ranking, docs, peers, values, comp,
                     market_pin=frozen.assets["chain"]["files"]["markets"])


def project_evidence(data, market):
    if "use_fields" not in data:
        data.update(field_order.evidence_inputs(data["docs"], data["comparison"], market))
    recoveries = {}
    for s, rows in data["audit"]["recoveries"].items():
        whole = data["docs"][s]["groups"]["reasons"]["value"]["whole"]
        recoveries[s] = {h: r for h, r in rows.items() if whole[h]["role"] == "核心"
                         and r["ref"] in whole[h]["sources"]}
    data["audit"] = dict(data["audit"], recoveries=recoveries)


def grounding(frozen, out, ranking, docs, peers, values, comp, *, market_pin):
    """Rebind the frozen business decisions to the supplied, checked ranking."""
    keys, scope = ranking["skus"], ranking["scope"]
    market, fields = ranking["config"]["market"], ranking["purposes"]
    votes, measures, axes = (frozen.load("grounding", k) for k in ("votes", "measures", "benefits"))
    needs = frozen.load("needs")
    refs = dict(peers=out.files["peers"], purposes=out.files["purposes"],
                values=frozen.assets["chain"]["files"]["values"], markets=market_pin,
                comparison=frozen.assets["comparison"]["sha256"], needs=frozen.assets["needs"]["files"]["graph"],
                catalogue=fingerprint([votes, axes, measures]))
    ground = dict(skus=keys, scope=scope, docs=ranking["docs"], nodes=peers["nodes"],
                  main=peers["tracking"]["main"], drivers=values["drivers"], topics=fields["topics"],
                  comparison=comp, purposes=fields, market=market, source=refs, measures=measures,
                  local=value_facets.local_benefits(values, needs, ranking["docs"], keys))
    graph = role_evidence.generate(ground, votes, axes)
    out.save("grounding", graph, role_evidence_check.verify(graph, ground, votes, axes))
    ground.update(graph=graph, members=ranking["markets"]["members"])
    return ground, ranking, docs


def unsafe_refs(data):
    result = {}
    for s, doc in data["docs"].items():
        params = data["comparison"]["products"][s]["parameters"]
        issues = role_evidence.conflicts(doc, params, data["market"])
        scope = evidence_scope.resolve(doc, issues)
        oracle = expected(doc, issues)
        links = data["purposes"]["products"][s]["links"]
        reasons = data["graph"]["products"][s]["reasons"]
        require(all(oracle.check_field(link) for link in links.values())
                and all(any(r["reason"] in oracle.priority for r in rows)
                        for rows in data["nodes"][s]["lead"].values())
                and {h for h, r in reasons.items() if r["role"] == "核心"} == oracle.priority,
                "主打范围与原始证据不一致")
        result[s] = {k for k, row in doc["passages"].items() if scope["closed"] or row[0] in scope["slots"]}
    return result


def inherited(frozen, data, blocked):
    """Never transfer an old judgment to a different prompt, text span or product."""
    prior = frozen.load("comparisons")["products"]
    index = reason_comparison.evidence(data)
    trial = reason_comparison.generate(data, data["skus"], index)["products"]
    cases = dict(reason_challenge.candidates(data, trial, index))
    keep = []
    for s, h, t, vote in frozen.load("comparisons", "votes"):
        key = s, h, t
        if key not in cases or blocked[t].intersection(vote["right"]) or blocked[s].intersection(vote["left"]):
            continue
        if reason_challenge.material(prior, index, key) == reason_challenge.material(trial, index, key):
            keep.append([s, h, t, vote])
    return {tuple(v[:3]) for v in keep}, keep


def offline(*args):
    raise RuntimeError("封存对照禁止新增模型判读")


def competitive_facts(frozen, out, data, ranking, blocked, *, metrics=None):
    keys = data["skus"]
    periods = ranking["markets"]["periods"]
    pin = dict(graph=out.files["grounding"], metrics=metrics or frozen.plan("chain")["metrics_sha256"],
               markets=data["source"]["markets"], periods=periods["recent"], channels=periods["channels"])
    data.update(cells=reason_comparison.calendar(ranking["weekly"], periods, keys), pin=pin)
    comparison, votes, counts = reason_order.build(data, keys, offline, 0, baseline=inherited(frozen, data, blocked))
    out.save("votes", votes)
    sha = out.save("comparisons", comparison, counts)
    data.update(reviews=comparison["products"], pins=dict(upstream=pin, chain=data["source"], comparisons=sha))
    facts = role_facts.generate(data, keys)
    out.save("facts", facts, role_facts_check.verify(facts, data, keys))
    return facts


def current_reviews(facts, reviews, blocked):
    """Old votes may refer to a peer that remains searchable but left the shortlist."""
    for s, t, h, quotes, i, j in reviews:
        pair = facts["products"][s]["comparisons"].get(t)
        if (pair and pair["relation"]["rank"] and h in pair["reasons"]
                and i not in blocked[s] and j not in blocked[t]):
            yield [s, t, h, quotes, i, j]


def market_roles(frozen, out, data, ranking, facts, blocked):
    keys = data["skus"]
    market = data["market"]
    grouping = {"P." + k for k in [*market["spec_fields"], market.get("capacity_field")] if k}
    original = {s: [row["sku"] for row in rows] for s, rows in data["main"].items()}
    pins = dict(facts=out.files["facts"], peers=out.files["peers"], periods=data["pin"]["periods"])
    common = dict(facts=facts, scope=data["scope"], nodes=data["nodes"], grouping=grouping)
    cd = dict(common, ranking=ranking, original=original, pins=pins)
    masks = role_core_order.rankings(cd)
    out.save("masks", masks)
    core = role_core.generate(cd, keys, masks)
    out.save("roles", core, role_core_check.verify(core, cd, keys, masks))
    dd = dict(common, core=core, masks=masks,
              pins=dict(core=out.files["roles"], masks=out.files["masks"], upstream=pins))
    surviving = current_reviews(facts, frozen.load("differences", "reviews"), blocked)
    reviews = role_diff_check.screen(dd, surviving)
    out.save("reviews", reviews)
    diff = role_diff.generate(dd, keys, reviews)
    out.save("differences", diff, role_diff_check.verify(diff, dd, keys, reviews))
    return diff, dd["pins"]


def recompute(frozen, out):
    data, ranking, originals = membership(frozen, out)
    downstream(frozen, out, data, ranking, originals)


def downstream(frozen, out, data, ranking, originals, *, metrics=None, choice_votes=None):
    keys, pin = data["skus"], out.files["grounding"]
    raw = dict(data, docs=originals)
    blocked = unsafe_refs(raw)
    facts = competitive_facts(frozen, out, data, ranking, blocked, metrics=metrics)
    diff, upstream = market_roles(frozen, out, data, ranking, facts, blocked)
    pins = dict(diff=out.files["differences"], profiles=frozen.assets["intake"]["sha256"], grounding=pin,
                upstream=upstream, periods=data["pin"]["periods"], channels=data["pin"]["channels"])
    bd = dict(facts=facts, scope=data["scope"], nodes=data["nodes"], ground=data["graph"],
              diff=diff, docs=originals, pins=pins)
    basis = driver_basis.generate(bd, keys)
    if choice_votes is not None:
        import choice_links

        needs = frozen.load("needs")
        options = choice_links.candidates(basis, originals, needs)
        retained = {k: choice_votes[k] for k in sorted(options.keys() & choice_votes.keys())}
        bd.update(needs=needs, choice_reviews=retained,
                  pins=dict(pins, reviews=fingerprint(retained), needs=frozen.assets["needs"]["files"]["graph"]))
        basis = driver_basis.generate(bd, keys)
    out.save("basis", basis, driver_basis_check.verify(basis, bd, keys))
    spec = frozen.plan("emerging")
    require(not spec.get("previous"), "前期跟踪图未绑定，不能替代原时间序列")
    pins = dict(basis=out.files["basis"], metrics=data["pin"]["metrics"],
                market_only=sorted(ranking["roster"].keys() - set(keys)), previous=None)
    ed = dict(scope=data["scope"], pins=pins, market=data["market"], basis=basis, previous=None,
              policy=spec["policy"], weekly=ranking["weekly"])
    trend = role_emerging_order.build(ed, keys)
    out.save("emerging", trend, role_emerging_check.verify(trend, ed, keys))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("destination", type=Path)
    parser.add_argument("--use-audit", nargs=3, metavar=("AUDIT", "AUDIT_SHA", "GRAPH_SHA"))
    args = parser.parse_args()
    source = Frozen(args.snapshot, args.sha256)
    target = Candidate(source, args.destination, args.use_audit)
    recompute(source, target)
    target.finish()
