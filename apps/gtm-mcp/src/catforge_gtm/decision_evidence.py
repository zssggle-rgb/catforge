"""Internal comparison paths. These never grant permission to write customer copy."""
from collections import defaultdict
from typing import Literal

from .catalog import Record, Text, known, require
from .category_projection import _direct_evidence
from .evidence_scope import available, bind, scope_for


class Connection(Record):
    standard: Text
    point: Text
    label: Text
    concern: Text
    reasons: tuple[Text, ...]
    axes: tuple[Text, ...]
    parameters: tuple[Text, ...]


class ValueSource(Record):
    kind: Literal["parameter", "claim"]
    label: Text
    value: Text
    evidence_id: Text
    field: Text | None = None
    boundary: str | None = None
    links: tuple[Connection, ...] = ()


def claim_sources(sku, profile, meta, drivers) -> tuple[ValueSource, ...]:
    """Only a retained point AND a verbatim path can support an internal comparison."""
    require(profile["identity"]["sku"] == sku and profile["source_sha256"] == meta["source"], "证据混款或混期")
    if not available(meta):
        return ()
    profile = bind(profile, meta)
    disputed = {v["evidence_id"] for v in profile.get("conflicts", ())}
    support = meta.get("decision_support")
    if support is None and {"disagreement", "removed_support"} & set(meta["limits"]):
        return ()
    paths = defaultdict(list)
    labels = {}
    for key, edges in _direct_evidence(profile, sku, profile["points"]).items():
        standard = profile["standards"].get(key)
        if not standard or not key.startswith(sku + "/") or key.split("/")[-1] in meta.get("decision_holds", ()):
            continue
        for point, anchors in edges.items():
            item = profile["points"][point]
            for anchor in anchors:
                if anchor["evidence_id"] in disputed:
                    continue
                reasons = tuple(sorted(h for h in anchor["reasons"]
                                       if support is None or point in support.get(h, ())))
                if not reasons:
                    continue
                ref = anchor["ref"]
                paths[ref].append(Connection(
                    standard=key, point=point, label=item["name"], reasons=reasons,
                    concern=profile["demand"][key]["need"].get("concern") or standard["question"],
                    axes=sorted(set(standard["codes"]) & drivers.keys()),
                    parameters=sorted({profile["parameters"][p]["field"] for p in item.get("parameters", ())
                                       if p in profile["parameters"]})))
                labels.setdefault(ref, item["name"])
    return tuple(ValueSource(kind="claim", label=labels[ref], value=profile["passages"][ref]["text"],
                             evidence_id=profile["passages"][ref]["evidence_id"] + "/" + ref,
                             links=links) for ref, links in paths.items())


def sources(materials, dictionary, claims):
    for item in materials:
        if item.kind != "parameter" or known(item.value) is None:
            continue
        spec = dictionary.get(item.label, {})
        if spec.get("status") == "已确认" and spec.get("label"):
            yield ValueSource(kind="parameter", field=item.label, label=spec["label"], value=str(item.value),
                              boundary=spec.get("boundary"), evidence_id=item.evidence_id)
    yield from claims


def project_sources(sku, profile, meta, drivers, materials, dictionary) -> tuple[ValueSource, ...]:
    """A located discrepancy holds its field and source. Unknown scope stays closed."""
    if not available(meta):
        return ()
    fields = {profile["parameters"][key]["field"] for key in (scope_for(meta) or {}).get("fields", ())
              if key in profile["parameters"]}
    for conflict in profile.get("conflicts", ()):
        param = profile["parameters"].get(conflict.get("field"))
        slot = conflict.get("slot")
        origin = profile["sources"].get(slot)
        audience = profile.get("audiences", {}).get(slot)
        if audience is not None:
            # Resolve provenance only. Audience text cannot support a product claim.
            if origin is not None or audience.get("kind") != "audience_text":
                return ()
            origin = audience
        if not param or not origin or not origin.get("evidence_id") or origin["evidence_id"] != conflict.get("evidence_id"):
            return ()
        fields.add(param["field"])
    claims = claim_sources(sku, profile, meta, drivers)
    return tuple(v for v in sources(materials, dictionary, claims) if v.field not in fields)
