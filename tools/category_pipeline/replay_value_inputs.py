"""Reproject only pinned, authorised BA-06 participants. Keep original join keys for offline replay."""
import argparse
import hashlib
import json
from pathlib import Path

from catforge_gtm.category_projection import _materials
from catforge_gtm.decision_inputs import DecisionInputs, Participant, named_axes
from catforge_gtm.decision_evidence import project_sources
from catforge_gtm.purchase_context import purchase_context
from catforge_gtm.product_diagnosis import Diagnosis, diagnosis_report
from catforge_gtm.products import PerformanceRequest
from check_value_comparison import check_sources
from expert_pack import scope_products
from intake import read, require


def project(args):
    receipt = read(args.scope, args.scope_sha256)
    manifest = read(args.pack / "manifest.json", receipt["pack"])

    def layer(name):
        return read(args.pack / name, manifest["files"][name])

    graph = layer("snapshot.json")
    basis = layer("basis.json")
    values = layer("values.json")
    require(basis["scope"] == graph["scope"] == values["scope"] and
            graph["edition"] == manifest["edition"] == receipt["edition"], "图层混版")
    raw = args.inputs.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == args.inputs_sha256, "封存输入摘要不符")
    records = [json.loads(line) for line in raw.splitlines()]
    selected = {p["sku"] for record in records for p in record["data"]["decision_inputs"]["products"]}
    intake = read(args.intake, graph["assets"]["intake"]["sha256"])
    selected_graph = dict(graph, products={k: graph["products"][k] for k in selected if k in graph["products"]})
    meta = scope_products(selected_graph, args.intake, basis["profiles"])
    drivers = {k: row["name"] for k, row in values["drivers"].items()}
    dictionary = receipt["dictionary"]
    projected = {}
    contexts = {}
    for sku, item in meta.items():
        profile = basis["profiles"][sku]
        materials = _materials(profile, graph["scope"]["dictionary_sha256"])
        claims = project_sources(sku, profile, item, drivers, materials, dictionary)
        doc = read(args.intake.with_name("sku-"+sku+".json"), intake["accepted"][sku]["sha256"])
        check_sources(dict(sku=sku, sources=[v.model_dump(mode="json") for v in claims]),
                      profile, doc, dictionary, drivers)
        projected[sku] = claims
        contexts[sku] = purchase_context(sku, profile, item, claims)
    for record in records:
        data = record["data"]
        inputs = data["decision_inputs"]
        require(data["version"] == receipt["version"] and inputs["edition"] == graph["edition"]
                and all(data["scope"][k] == manifest[k] for k in ("project_id", "category_code")), "封存输入版本不符")
        participants = [Participant.model_validate(dict(p, sources=projected.get(p["sku"], ()),
                                                        purchase=contexts.get(p["sku"])))
                        for p in inputs["products"]]
        updated = DecisionInputs.model_validate(dict(inputs, products=participants, axes=named_axes(participants, drivers)))
        payload = {k: data[k] for k in Diagnosis.model_fields}
        refreshed = diagnosis_report(Diagnosis.model_validate(dict(payload, decision_inputs=updated)),
                                      PerformanceRequest(own=data["own"]["identity"]["sku"], view="diagnosis"))
        yield dict(record, data=refreshed.model_dump(mode="json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pack", "scope", "inputs", "intake"):
        parser.add_argument("--"+name, type=Path, required=True)
    for name in ("inputs", "scope"):
        parser.add_argument("--"+name+"-sha256", required=True)
    for row in project(parser.parse_args()):
        print(json.dumps(row, ensure_ascii=False))
