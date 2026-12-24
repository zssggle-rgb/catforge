"""Link frozen, scoped references. The current graph and VOC checks are separate inputs."""
import json
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal

from tools.fact_graph.review import hash_of
from .checker_policy import CheckerPolicy
from .daily import FEEDS, Operator, attach_daily
from .sources import _key, eligible_peer, require


@dataclass(frozen=True)
class Evidence:
    project_id: str
    category_code: str
    daily: list[dict]
    operators: list[dict]
    domain: dict | None
    voc: list[dict]
    voc_project: str | None
    checker_policy: dict | None = None
    inventory: list[dict] | None = None
    pool: dict | None = None

    @classmethod
    def select(cls, cfg, daily, operators, domain, voc, voc_project, checker_policy=None, inventory=None):
        """Only include category-labelled rows. Keep unassigned hits in the source extract."""
        labels = cfg.facts["category"]["price_labels"]
        return cls(cfg.project, cfg.category, [r for r in daily if r["category"] in labels], operators, domain,
                   [r for r in voc if r["category_code"] == cfg.category], voc_project, checker_policy, inventory)

    @classmethod
    def read(cls, path):
        return cls(**json.loads(path.read_bytes())) if path else None

    def payload(self):
        data = asdict(self)
        if self.pool is None:
            del data["pool"]
        if self.inventory is None:
            del data["inventory"]
        if self.checker_policy is None:
            del data["checker_policy"]  # preserve historical frozen digests
        return data

    @property
    def digest(self):
        return hash_of(self.payload())


def _bind(graph, source, rows, cutoff, **details):
    key = "source:" + source
    digest = hash_of(rows)
    loaded = bool(rows)
    graph.nodes[key]["data"].update(status="bound" if loaded else "missing")
    if loaded:
        ref = "snapshot:" + source
        graph.node(ref, source=source, digest=digest, cutoff=cutoff, **details)
        graph.link(key, "bound_to", ref)
    return dict(rows=len(rows), digest=digest, cutoff=cutoff, **details)


def _matching(item, model, brands):
    return (item and item["status"] == "matched" and _key(item["model_name"]) == _key(model)
            and _key(item["brand_name"]) in {_key(b) for b in brands})


def _voc(graph, roster, evidence, gaps):
    samples = {}
    for r in evidence.voc:
        require(r["category_code"] == evidence.category_code and evidence.voc_project
                and r["source_project"] == evidence.voc_project, "VOC source mismatch")
        sku = r["sku"]
        if not _matching(roster.get(sku), r["model_name"], [r["brand"]]):
            gaps.append(dict(source="voc", sku=sku, reason="unresolved_sku", evidence_id=hash_of(r)))
            continue
        key = (r["release_id"], r["sample_id"])
        numerator, denominator = r["numerator_n"], r["denominator_n"]
        require(r["release_id"] and r["sample_id"] and r["denominator_type"] and
                0 <= numerator <= denominator <= r["valid_doc_n"], "Invalid VOC denominator")
        lineage = {k: r[k] for k in ("source_project", "release_id", "sample_id", "month", "platform",
                                     "source_kind", "sku", "valid_doc_n", "rule_version")}
        sample = "sample:" + hash_of(key)
        if key not in samples:
            samples[key] = lineage
            graph.node(sample, **lineage, evidence_id=hash_of(lineage))
            graph.link("sku:" + sku, "has_sample", sample)
            graph.link(sample, "reported_by", "source:voc_scope")
        require(samples[key] == lineage, "Conflicting VOC sample")
        metric = "feedback:" + hash_of([key, r["dimension"], r["term_a"], r["term_b"], r["metric_code"]])
        graph.node(metric, **{k: r[k] for k in ("dimension", "term_a", "term_b", "metric_code",
                                              "numerator_n", "denominator_type", "denominator_n",
                                              "business_approved_doc_n", "evidence_ref_digest")},
                   evidence_id=hash_of(r), raw_access="not_granted")
        graph.link(sample, "has_feedback", metric)
        graph.link(metric, "reported_by", "source:voc")
    return list(samples.values())


def _changed(domain, ledger, matched):
    old, new = {}, {}
    period = domain["scope"]["period"]
    for row in domain["old"]:
        if row["model_code"] in matched and row["period_label"] == period:
            key = row["model_code"], row["channel"]
            require(key not in old, "Duplicate upstream weekly key")
            old[key] = row["quantity_units"], row["amount_cny"]
    for row in ledger:
        if row["sku"] in matched and row["week"] == period:
            new[row["sku"], row["channel"]] = row["units"], row["revenue"]
    def numbers(values):
        return tuple(None if v is None else Decimal(str(v)) for v in values) if values else None
    return sorted({k[0] for k in old.keys() | new.keys() if numbers(old.get(k)) != numbers(new.get(k))})


def member_union(nodes, edges, groups):
    """Use the distinct member set across the selected groups, including unresolved denominator members."""
    chosen = set(groups)
    selected = {n["id"]: n for n in nodes if n["id"] in chosen and n["kind"] in ("market", "battlefield")}
    require(chosen and selected.keys() == chosen, "Unknown group")
    members = defaultdict(set)
    for edge in edges:
        if edge["kind"] == "member_of" and edge["to"] in chosen:
            members[edge["to"]].add(edge["from"].removeprefix("sku:"))
    known, unknown = set(), set()
    for key, node in selected.items():
        data = node["data"]
        require(len(members[key]) + len(data["unresolved"]) == data["denominator"], "Membership count mismatch")
        known.update(members[key])
        unknown.update(data["unresolved"])
    return dict(skus=sorted(known), unresolved=sorted(unknown), denominator=len(known | unknown))


def _domain(graph, roster, domain, ledger, gaps, sources):
    scope = domain["scope"]
    require(all(scope[k] == graph.scope[k] for k in ("project_id", "category_code"))
            and domain["source"] == "default" and domain["brain_id"] and domain["current"].endswith("-current")
            and all(re.fullmatch("[a-f0-9]{64}", v) for v in
                    (domain["manifest"], domain["facts"], domain["battle"], scope["snapshot"])),
            "Invalid upstream graph scope")
    matched = set()
    for sku, row in domain["skus"].items():
        if _matching(roster.get(sku), row["model"], [row["brand"], row["sub"]]):
            matched.add(sku)
        else:
            gaps.append(dict(source="product", sku=sku, reason="unresolved_sku", evidence_id=row["ref"]))
    changed = _changed(domain, ledger, matched)
    context = dict(brain_id=domain["brain_id"], current=domain["current"], source_id=domain["source"],
                   snapshot=scope["snapshot"], fact_manifest=domain["facts"], battle_manifest=domain["battle"],
                   purchase_manifest=domain["manifest"])
    for source, field in (("product", "groups"), ("members", "members"), ("ranks", "ranks"),
                          ("manufacturer", "claims")):
        rows = domain[field]
        if field == "ranks":
            rows = rows + domain.get("reverse_evidence", [])
        period = max((x["period"] for x in rows), default=None) if field == "claims" else scope["period"]
        sources[source] = _bind(graph, source, rows, period, **context)
    for kind, field, source in (("claim", "claims", "manufacturer"), ("product_group", "groups", "product")):
        for row in domain[field]:
            if row["sku"] in matched:
                key = kind + ":" + row["ref"]
                graph.node(key, **row, evidence_id=row["ref"])
                graph.link("sku:" + row["sku"], "has_" + kind, key)
                graph.link(key, "reported_by", "source:" + source)
    members = defaultdict(set)
    for row in domain["members"]:
        sku, kind = row["sku"], row["kind"]
        require(kind in ("market", "battlefield") and sku in domain["skus"], "Invalid membership")
        ref = kind + ":" + row["ref"]
        if ref not in graph.nodes:
            graph.node(ref, name=row["name"], evidence_id=row["ref"])
            graph.link(ref, "reported_by", "source:members")
        require(graph.nodes[ref]["data"]["name"] == row["name"], "Conflicting group name")
        if sku in matched:
            graph.link("sku:" + sku, "member_of", ref, role=row["role"], evidence_id=row["evidence_id"])
        members[ref].add(sku)
    for ref, skus in members.items():
        graph.nodes[ref]["data"].update(denominator=len(skus), unresolved=sorted(skus - matched),
                                        population="upstream_members_only")
    affected = 0
    for row in domain["ranks"]:
        a, b = row["anchor"], row["peer"]
        require(a != b and row["types"] and {a, b} <= domain["skus"].keys(), "Invalid directed pair")
        if not {a, b} <= matched:
            gaps.append(dict(source="ranks", sku=a, peer=b, reason="unresolved_pair", evidence_id=row["evidence_id"]))
            continue
        if not eligible_peer(roster[b]):
            gaps.append(dict(source="ranks", sku=a, peer=b, reason="ineligible_peer", evidence_id=row["evidence_id"]))
            continue
        review = a in changed or b in changed
        affected += int(review)
        pair = "choice:" + hash_of([a, b])
        graph.node(pair, **row, period=scope["period"], input_changed=review, applicable_to_new_batch=False)
        graph.link("sku:" + a, "compares_to", pair)
        graph.link(pair, "peer", "sku:" + b)
        graph.link(pair, "reported_by", "source:ranks")
    for row in domain.get("reverse_evidence", []):
        a, b = row["anchor"], row["peer"]
        require({a, b} <= matched and eligible_peer(roster[a]) and roster[b]["own"] is True and row["types"],
                "Invalid reverse evidence")
        pair = "choice:" + hash_of([a, b])
        review = a in changed or b in changed
        affected += int(review)
        graph.node(pair, **row, reverse_only=True, period=scope["period"], input_changed=review,
                   applicable_to_new_batch=False)
        graph.link("sku:" + b, "has_reverse_evidence", pair)
        graph.link(pair, "reported_by", "source:ranks")
        graph.link(pair, "observed_from", "sku:" + a)
    return dict(matched=len(matched), missing=sorted(roster.keys() - matched),
                market_members=len(set().union(*(v for k, v in members.items() if k.startswith("market:")))),
                changed_skus=changed, impacted_pairs=affected)


def attach(graph, cfg, roster, ledger, evidence):
    require((evidence.project_id, evidence.category_code) == (cfg.project, cfg.category), "Wrong evidence scope")
    ops = [Operator(**r) for r in evidence.operators]
    policy = CheckerPolicy(**evidence.checker_policy) if evidence.checker_policy is not None else None
    counts, gaps = attach_daily(graph, cfg, roster, evidence.daily, ops, policy)
    sources = {}
    for feed in FEEDS:
        rows = [r for r in evidence.daily if r["source"] == feed]
        sources[feed] = _bind(graph, feed, rows, max((r["day"] for r in rows), default=None),
                              days=sorted({r["day"] for r in rows}), platforms=sorted(
                                  {r["platform"] for r in rows if r["platform"]}))
    if policy:
        sources["checker"].update(policy_digest=policy.digest, policy_version=policy.version,
                                  evidence_id=policy.evidence_id)
    sources["identity"] = _bind(graph, "identity", evidence.operators, None)
    summary = _domain(graph, roster, evidence.domain, ledger, gaps, sources) if evidence.domain else None
    samples = _voc(graph, roster, evidence, gaps)
    cutoff = max((r["month"] for r in evidence.voc), default=None)
    sources["voc"] = _bind(graph, "voc", evidence.voc, cutoff)
    sources["voc_scope"] = _bind(graph, "voc_scope", samples, cutoff)
    return dict(sources=sources, daily=counts, domain=summary, samples=len(samples),
                voc_skus=len({r["sku"] for r in samples}), gaps=gaps)
