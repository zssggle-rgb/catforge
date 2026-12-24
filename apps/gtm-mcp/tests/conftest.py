"""Build temporary synthetic archives with the repository's own graph generators."""

import json
import sys
from pathlib import Path

import pytest

from catforge_gtm.catalog import Grant, Scope, canonical_hash

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/fact_graph"))
sys.path.insert(0, str(ROOT / "tools/competitor_graph"))
import review
from test_review import sample

CONFIG = ROOT / "configs/fact-graph/refrigerator.json"


@pytest.fixture
def grant():
    return Grant(own={"A", "B"}, competitors={"X", "Y", "Z"}, evidence=True)


@pytest.fixture
def scope(tmp_path):
    config, _ = review.load_config(CONFIG)
    records = []
    for idx, sku in enumerate("ABXYZCDEF", 1):
        data = sample(config)
        for kind in ("sku_selling_points", "sku_attributes"):
            row = data[kind][0]
            model = ("共用" if sku in "YZ" else sku) + "型-1"
            row.update(model_code=sku, model_name=model)
            if kind == "sku_selling_points":
                row.update(id=idx, brand=sku, data_period=config["periods"]["manufacturer"])
            else:
                row.update(brand_name=sku, brand_code=sku)
            records.append(dict(input=kind, table=config["inputs"][kind]["table"], row=row))
    source = tmp_path / "source"
    source.write_text("".join(json.dumps(row) + "\n" for row in records))
    directory = tmp_path / "facts"
    manifest = review.materialize(CONFIG, source, directory)
    # Test-only publication metadata. No real price feed, graph service or model call.
    manifest.update(scope=config["publication_scope"]["name"], omitted_inputs=[],
                    input_rows=dict.fromkeys(config["inputs"], 0))
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return Scope(instance="fixture", source_id="fixture", project_id=config["project_id"],
                 category_code=config["category"]["code"], snapshot=manifest["batch_key"],
                 fact_manifest_hash=canonical_hash(manifest), period="W1", algorithm="fixture-1")
