"""Frozen inputs for a single product-to-demand review. No graph writes."""

from dataclasses import dataclass
from pathlib import Path

from analysis import require
from demand_review import common_subset, compare
from product_material import ProductMaterial, ask_json, fingerprint, pinned
from product_review import structural_check


@dataclass(frozen=True)
class Inputs:
    source: ProductMaterial
    product: dict
    view: dict
    runs: list

    @property
    def seal(self):
        return fingerprint([self.source.checksum, self.product, self.view, self.runs])

    @property
    def points(self):
        return self.product["points"]

    @property
    def directions(self):
        return self.view["directions"]

    def evidence(self, point):
        """Preserve locations and role. An excerpt alone is never a comparison score."""
        p = self.points[point]
        return set(p["basis"] + p["function"] + p["performance"] + p["technology"])

    def standard(self, run, uid):
        question = self.runs[run]["questions"][uid.split(".")[0]]
        return question["standards"][uid]


def load_inputs(src, bundle: Path, sha):
    manifest = pinned(bundle, sha)

    def read(entry):
        name, checksum = entry
        require(Path(name).name == name and not (bundle.parent / name).is_symlink(), "只读同目录封存文件")
        return pinned(bundle.parent / name, checksum)

    product, approved = read(manifest["product"]), read(manifest["approval"])
    view, blind = read(manifest["view"]), read(manifest["reference"])
    pairs = [(read(p), read(v)) for p, v in manifest["pairs"]]
    return validate_inputs(src, product, approved, view, blind, pairs)


def validate_inputs(src, product, approved, view, blind, pairs, *, partial=False):
    structural_check(src, product)
    require(approved["candidate"] == fingerprint(product) and approved["passed"]
            and not approved["changes"] and not approved["pending"] and approved["coverage"]
            and all(approved["coverage"].values()), "产品画像未经复验")
    links = (common_subset if partial else compare)(src, blind, pairs)
    data = Inputs(src, product, view, [p for p, _ in pairs])
    require(view["evidence"] == src.checksum and view["identity"] == src.source["identity"]
            and view["blind"] == fingerprint(blind) and view["status"] == "需求假设"
            and view["feedback"] == "未验证" and view["review_status"] == "candidate"
            and view["candidates"] == [fingerprint(x) for x in data.runs]
            and all(x["product_reading"] == fingerprint(product) for x in data.runs), "输入画像不同款或不同版")
    require(data.directions and not data.directions.keys() & view["pending"].keys()
            and data.directions.keys() <= links.keys()
            and data.directions.keys() | view["pending"].keys() == blind["tests"].keys(), "需求方向缺失或混入待核内容")
    for key, d in data.directions.items():
        require(d["links"] == links[key] and d["compare"].strip() and d["question"].strip(), "需求标准错配")
        shared = set.intersection(*[{r for uid in ids for r in data.standard(i, uid)["refs"]}
                                     for i, ids in enumerate(d["links"])])
        require(shared and sorted(shared) == d["refs"], "需求原话与逐次标准不符")
    return data


def classify(ask, prompt, packet, keys, choices):
    """One verdict per input. Empty is intentional. Invalid syntax never becomes a negative."""
    def parse(data):
        if isinstance(data, dict) and set(data) == {"form"}:
            data = data["form"]
        require(isinstance(data, dict) and data.keys() == keys.keys(), "完整填写 form 各键")
        output = {}
        for key, values in data.items():
            require(isinstance(values, list) and all(isinstance(v, str) and v.lstrip("?") in choices
                    and not v.startswith("??") for v in values), "用编号数组，前提加问号，缺证用空数组")
            require(len({v.lstrip("?") for v in values}) == len(values), "同一对不能重复或兼任两种角色")
            output[key] = sorted(values)
        return output

    return ask_json(ask, prompt, dict(**packet, form={k: [] for k in keys}), parse)
