"""Read a frozen refresh packet. Separate provenance, current content and historical pairs."""
from collections import defaultdict
from dataclasses import dataclass
import re

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import configuration, require
from tools.sku_profiles.sku_identity import registered, same
from .candidates import impact
from .sources import fingerprints

DATES = {"online_month", "online_week"}


@dataclass(frozen=True)
class Document:
    period: str
    row_id: int
    slots: dict[int, tuple[str, str, str]]

    def reference(self):
        return dict(period=self.period, row=self.row_id, content=hash_of(sorted(self.slots.items())))


@dataclass(frozen=True)
class Record:
    sku: str
    identity: dict
    documents: list[Document]
    prior: Document | None
    attributes: dict
    old_attributes: dict
    remap: list
    legacy: list
    holds: list
    business: dict


def clean(value):
    return "" if value is None or str(value).strip() in ("-", "") else str(value).strip()


def document(period, row, items):
    indexed = {}
    for item in items:
        i = int(item["slot"])
        require(i not in indexed, "Repeated evidence slot")
        values = tuple(clean(item[k]) for k in ("tag", "title", "description"))
        if any(values[1:]):
            indexed[i] = values
    return Document(period, row, indexed)


def _legacy(roster, entries):
    rows = [dict(x, row={k: v for k, v in x["row"].items() if k not in DATES})
            if x["source"] == "attributes" else x for x in entries]
    return fingerprints(roster, rows)


def _record(raw, row, entries, cfg, groups):
    s = row["model_code"]
    prior = raw["before"].get(s)
    baseline = raw["baseline"].get(s)
    before = raw["inventory"].get(s, [])
    keys = {v["period"]: v for v in before}
    holds, documents, mapped, remap = [], [], [], []
    attrs = [x["row"] for x in entries if x["source"] == "attributes"]
    items = [x["row"] for x in entries if x["source"] == "manufacturer"]
    if (len(keys) != len(before) or len({v["data_period"] for v in items}) != len(items)
            or len({v["id"] for v in items}) != len(items)):
        holds.append("ambiguous_records")
    if len(attrs) != 1 or not items:
        holds.append("missing_or_ambiguous_source")
    elif not same(attrs[0]["model_name"], row["model_name"]) or not registered(row["brand_name"], attrs[0]):
        holds.append("identity")
    columns = cfg.facts["inputs"]["sku_selling_points"]["slot_columns"]
    for x in items:
        period = x["data_period"]
        if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period or ""):
            holds.append("period")
            continue
        if (not same(x["model_name"], row["model_name"]) or not same(x["brand"], row["brand_name"])
                or x["category"] not in cfg.facts["category"]["price_labels"]):
            holds.append("identity")
        cells = [dict(slot=i, **{k: x[v.format(slot=i)] for k, v in columns.items()}) for i in groups]
        documents.append(document(period, x["id"], cells))
        old = keys.get(period)
        if old is not None:
            if (not same(old["model"], x["model_name"]) or not same(old["brand"], x["brand"])
                    or old["category"] != x["category"]):
                holds.append("identity")
                continue
            mapped.append(dict(source="manufacturer", row=dict(x, id=old["id"])))
            if old["id"] != x["id"]:
                remap.append([period, old["id"], x["id"]])
    documents.sort(key=lambda d: d.period)
    old_doc = None
    if prior:
        if not documents or documents[-1].period < prior["period"]:
            holds.append("source_withdrawn")
        known = raw["positions"].get(s)
        if known is None:
            # Some archived reports contain only the hash. Only recover if ALL periods
            # match the prior signed positioning digest with their original IDs.
            if (len(mapped) == len(before) and baseline and
                    fingerprints([row], mapped)[s]["positioning"] == baseline["positioning"]):
                d = next(v for v in documents if v.period == prior["period"])
                known = [dict(slot=i, tag=t, title=a, description=b) for i, (t, a, b) in d.slots.items()
                         if groups[i] != "selling_point"]
            else:
                holds.append("missing_prior_position")
        if known is not None:
            old_doc = document(prior["period"], prior["row_id"], known + prior["claims"])
    if documents and not any(groups[i] == "selling_point" for i in documents[-1].slots):
        holds.append("empty_material")
    if baseline and "scope" in raw["control"].get(s, []):
        holds.append("scope")
    fields = cfg.facts["inputs"]["sku_attributes"]["parameter_fields"]
    values = {k: clean(attrs[0].get(k)) for k in fields} if len(attrs) == 1 else {}
    return Record(s, row, documents, old_doc, values, (prior or {}).get("attributes", {}),
                  sorted(remap), raw["control"].get(s, []), sorted(set(holds)),
                  fingerprints([row], entries, business=True)[s])


def extract(raw, selected):
    cfg = configuration(raw["category_code"])
    roster = {item["model_code"]: item for item in raw["roster"]}
    require(cfg.project == raw["project_id"] and len(roster) == len(raw["roster"])
            and set(selected) <= roster.keys(), "Invalid source population")
    by_sku = defaultdict(list)
    for entry in raw["material"]:
        sku = entry["row"]["model_code"]
        require(entry["source"] in ("attributes", "manufacturer") and sku in roster, "Out of scope material")
        by_sku[sku].append(entry)
    require(impact(raw["baseline"], _legacy(raw["roster"], raw["material"])) == raw["control"],
            "Legacy comparison cannot be reproduced")
    spec = cfg.facts["inputs"]["sku_selling_points"]
    groups = {i: g["output_kind"] for g in spec["slot_groups"] for i in g["slots"]}
    return {s: _record(raw, roster[s], by_sku[s], cfg, groups) for s in sorted(selected)}, groups
