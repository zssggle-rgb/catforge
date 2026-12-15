"""Build a versioned metadata graph. No question IDs or runtime evaluation of formulas."""

import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from graphlib import CycleError, TopologicalSorter

from tools.fact_graph.review import hash_of
from .sources import ACTIVE, Config, Extract, require

# Restrict approved operators to their dimensional signatures. Inputs are ordered.
SIGNATURES = {
    "units": ("sum_units", "台", [], "retail.sale_num", "机型 × 周 × 渠道"),
    "revenue": ("sum_revenue", "元", [], "retail.sale_amt", "机型 × 周 × 渠道"),
    "asp": ("weighted_average", "元/台", ["revenue", "units"], None, "机型 × 目标周段 × 渠道范围"),
    "unit_change": ("period_delta", "台、%", ["units"], None, "机型 × 相邻可比窗口"),
    "unit_gap": ("own_minus_other", "台", ["units"], None, "A/X × 周 × 渠道"),
    "asp_gap": ("other_minus_own", "元/台", ["asp"], None, "A/X × 周 × 渠道"),
}

GUARDS = {
    "units": {"week", "dupes"}, "revenue": {"week", "dupes"}, "asp": {"amount"},
    "unit_change": {"week"}, "unit_gap": {"pair"}, "asp_gap": {"pair"},
}


@dataclass(frozen=True)
class Definition:
    id: str
    label: str
    unit: str
    grain: str
    method: str
    depends: list[str]
    reads: list[str]
    rules: list[str]
    operation: str
    min_weeks: int


def definitions(catalog):
    result = {}
    for item in catalog["definitions"]:
        definition = Definition(**item)
        require(re.fullmatch(r"[a-z_]+@[1-9]\d*", definition.id), "Invalid definition version")
        code = definition.id.split("@")[0]
        require(code not in result, "Multiple active definitions")
        result[code] = definition
    require(result.keys() == SIGNATURES.keys(), "Incomplete pilot definitions")
    deps = {key: row.depends for key, row in result.items()}
    require(all(set(names) <= result.keys() for names in deps.values()), "Unknown dependency")
    try:
        TopologicalSorter(deps).prepare()
    except CycleError as exc:
        raise ValueError("Cyclic metric dependency") from exc
    for code, row in result.items():
        op, unit, inputs, field, grain = SIGNATURES[code]
        require((row.operation, row.unit, row.depends, row.grain) == (op, unit, inputs, grain),
                f"Invalid metric signature: {code}")
        require(row.min_weeks == (2 if code == "unit_change" else 1), "Invalid window")
        require(row.rules and set(row.rules) <= catalog["rules"].keys(), "Unknown guard")
        require(GUARDS[code] <= set(row.rules), "Missing mandatory guard")
        require(row.method.strip() and row.label.strip(), "Missing definition")
        if field:
            fields = {"retail." + k for k in ("model_code", "channel_type", "dt_year", "dt_week", "write_time")}
            require(set(row.reads) == fields | {field}, "Unexpected source fields")
            require(catalog["sources"]["retail"]["units"][field.split(".")[1]] == unit, "Field unit mismatch")
        else:
            require(not row.reads, "Derived metric cannot bypass dependencies")
    return result


@dataclass(frozen=True)
class Scope:
    project_id: str
    category_code: str
    version: str
    batch_id: str
    review_status: str = "candidate"


class Graph:
    def __init__(self, scope: Scope):
        self.scope = asdict(scope)
        self.nodes = {}
        self.edges = {}

    def node(self, key, **data):
        require(key not in self.nodes, "Duplicate node")
        self.nodes[key] = {**self.scope, "id": key, "kind": key.split(":")[0], "data": data}

    def link(self, start, relation, end, **data):
        require(start in self.nodes and end in self.nodes, f"Unresolved edge: {relation}")
        key = start, relation, end
        require(key not in self.edges, "Duplicate edge")
        self.edges[key] = {**self.scope, "from": start, "kind": relation, "to": end, "data": data}

    def records(self):
        return ([self.nodes[k] for k in sorted(self.nodes)], [self.edges[k] for k in sorted(self.edges)])


def build_graph(cfg: Config, frozen: Extract, roster: dict, weekly: list, tools: list, supplement=None):
    catalog = cfg.catalog
    active = definitions(catalog)
    require(re.fullmatch(r"[1-9]\d*\.\d+", catalog["version"]), "Invalid catalog version")
    batch = hash_of([frozen.digest, cfg.facts, cfg.model, catalog, tools])
    if supplement:
        batch = hash_of([batch, supplement])
    graph = Graph(Scope(cfg.project, cfg.category, catalog["version"], batch))
    category = "category:" + cfg.category
    graph.node(category, label=cfg.facts["category"]["name"])
    graph.node("batch:input", digest=frozen.digest, weeks=frozen.weeks,
               roster_digest=hash_of(frozen.roster), roster_version=frozen.roster[0]["version"])
    for name, source in catalog["sources"].items():
        require(source["time"] and source["grain"], "Missing time or grain")
        if name in ACTIVE:
            require(set(source["time"].split("/")) <= set(source["fields"]), "Unknown time field")
        ref = "source:" + name
        graph.node(ref, **source, locator=cfg.tables.get(name),
                   status="bound" if name in ACTIVE else "requires_evidence" if
                   source["kind"] == "evidence_required" else "catalog_only")
        if name in ACTIVE:
            graph.link(ref, "bound_to", "batch:input")
        for field in source.get("fields", []):
            key = f"field:{name}.{field}"
            graph.node(key, name=field, unit=source.get("units", {}).get(field))
            graph.link(key, "from_source", ref)
    for source in ("scope", "attributes"):
        graph.link("source:retail", "requires_identity", "source:" + source)
    for rule, details in catalog["rules"].items():
        graph.node("rule:" + rule, **details)
    for code, row in active.items():
        graph.node("metric:" + code, label=row.label, unit=row.unit)
    for code, row in active.items():
        definition = "definition:" + row.id
        graph.node(definition, **asdict(row), digest=hash_of(asdict(row)))
        graph.link("metric:" + code, "defined_by", definition)
        graph.link(definition, "applies_to", category)
        for dep in row.depends:
            graph.link(definition, "uses_metric", "metric:" + dep)
        for name in row.reads:
            graph.link(definition, "reads", "field:" + name)
        for rule in ("grant", "sku", "epoch", *row.rules):
            graph.link(definition, "checked_by", "rule:" + rule)
    for tool in tools:
        key = "tool:" + tool["name"]
        graph.node(key, **tool)
        for arg in tool["inputs"]:
            key_arg = f"input:{tool['name']}.{arg}"
            graph.node(key_arg, name=arg)
            graph.link(key, "accepts", key_arg,
                       required=arg in tool["required_inputs"] if "required_inputs" in tool else None)
        for source in tool["sources"]:
            graph.link(key, "needs_source", "source:" + source)
        for name, output in tool["outputs"].items():
            graph.link(key, "references_output", "metric:" + name, **output)
    # Compact references only. Neither raw source rows nor consumer reports belong in this graph.
    for code, item in roster.items():
        key = "sku:" + code
        graph.node(key, status=item["status"], own=item["own"], in_pool=item["in_pool"],
                   evidence_id=item["evidence_id"], attribute_evidence=item["attribute_evidence"])
        graph.link(key, "listed_in", "batch:input")
    for point in weekly:
        row = point["data"]
        key = "observation:" + point["id"]
        graph.node(key, week=row["period_label"], channel=row["channel"], evidence_id=point["id"])
        graph.link("sku:" + row["model_code"], "has_observation", key)
        graph.link(key, "observed_in", "batch:input")
    return graph


def coverage(roster, weeks, ledger):
    groups = defaultdict(dict)
    for row in ledger:
        groups[row["sku"], row["channel"]][row["week"]] = row
    channels = sorted({r["channel"] for r in ledger})
    rows = []
    for code, item in roster.items():
        if item["status"] != "matched":
            continue
        for channel in channels:
            observed = groups[code, channel]
            rows.append(dict(sku=code, channel=channel, weeks=sorted(observed),
                             missing=[w for w in weeks if w not in observed],
                             **{f"unknown_{key}": sorted(w for w, v in observed.items() if v[key] is None)
                                for key in ("units", "revenue", "average_cny")}))
    return {"identities": dict(Counter(item["status"] for item in roster.values())),
            "observed_channels": channels, "requested_weeks": weeks, "by_sku": rows}


def trace(nodes, edges, start, reverse=False):
    """Follow lineage in either direction. Tool references are terminal in impact queries."""
    require(start in {n["id"] for n in nodes}, "Unknown start")
    adjacency = defaultdict(list)
    for edge in edges:
        if edge["kind"] in ("listed_in", "has_observation", "observed_in") and not start.startswith("sku:"):
            continue
        left, right = edge["from"], edge["to"]
        if reverse:
            left, right = right, left
        adjacency[left].append((right, edge))
    seen, queue, links = set(), [start], []
    while queue:
        current = queue.pop()
        if current in seen:
            continue
        seen.add(current)
        for key, edge in adjacency[current]:
            links.append(edge)
            if (edge["kind"] == "peer" and not reverse) or (edge["kind"] == "compares_to" and reverse):
                seen.add(key)
                continue
            queue.append(key)
    if not reverse and start.startswith("metric:"):
        for edge in edges:
            if edge["kind"] == "references_output" and edge["to"] == start:
                links.append(edge)
                seen.add(edge["from"])
    return {"nodes": [n for n in nodes if n["id"] in seen], "edges": links}
