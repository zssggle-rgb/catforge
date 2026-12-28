"""Project approved washing loads after reproducing the original, sealed input."""
from copy import deepcopy
import re
from typing import TypedDict

from field_order import evidence_inputs
from intake import require
from weekly_inputs import pinned


class Reading(TypedDict):
    brand: str
    model: str
    registered: str
    wash_kg: str
    image_id: int
    image_sha256: str
    mpc_id: int
    period: str
    evidence: str


def _parameter(sku, row: Reading, data):
    identity = data["originals"][sku]["identity"]
    source = data["originals"][sku]["groups"]["facts"]["value"]["parameters"]["P.conpacity"]
    require(identity["sku"] == sku and all(row[k] == identity[k] for k in ("brand", "model"))
            and row["model"] and row["brand"], "容量复核型号不符")
    require(all(type(row[k]) is int and row[k] > 0 for k in ("image_id", "mpc_id"))
            and re.fullmatch(r"[0-9a-f]{64}", row["image_sha256"])
            and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", row["period"])
            and row["evidence"].strip(), "缺少同款图片依据")
    value = row["wash_kg"]
    require(re.fullmatch(r"[0-9]+\.[0-9]{2}", value) and float(value) > 0, "洗涤容量无效")
    require(source["field"] == "conpacity" and source["raw"] in (row["registered"], value)
            and source["raw"] == data["params"][sku]["conpacity"]
            and source == data["registered"]["products"][sku]["parameters"]["P.conpacity"],
            "容量登记变化，需要重新核图")
    return dict(source, raw=value, evidence_id=f"model_point_comparison_image:{row['image_id']}:conpacity")


def apply_review(data, anchor):
    """Only use the reviewed image for the exact SKU. Keep raw intake and comparison files immutable."""
    if "wash_capacity" not in anchor:
        return
    review = pinned(anchor["wash_capacity"])
    rows = review["corrections"]
    require(review["schema"] == "wash-capacity-v1" and review["review_status"] == "approved"
            and review["reference"].strip() and review["category_code"] == data["scope"]["category_code"] == "WASHER"
            and review["project_id"] == data["scope"]["project_id"] and data["market"]["capacity_field"] == "conpacity"
            and rows and rows.keys() <= data["originals"].keys(), "容量复核范围或批准状态不符")
    checked = {sku: _parameter(sku, row, data) for sku, row in rows.items()}
    docs = dict(data["originals"])
    products = dict(data["registered"]["products"])
    params = dict(data["params"])
    for sku, item in checked.items():
        docs[sku] = deepcopy(docs[sku])
        docs[sku]["groups"]["facts"]["value"]["parameters"]["P.conpacity"] = item
        entry = products[sku]
        products[sku] = dict(entry, parameters={**entry["parameters"], "P.conpacity": item})
        params[sku] = dict(params[sku], conpacity=item["raw"])
    projected = evidence_inputs(docs, dict(data["registered"], products=products), data["market"])
    data.update(params=params, **projected)
