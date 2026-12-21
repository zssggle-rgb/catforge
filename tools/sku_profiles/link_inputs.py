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

    @property
    def narrowed(self):
        return self.view.get("narrowed", {})

    @property
    def model_directions(self):
        return {k: d for k, d in self.directions.items() if k not in self.narrowed}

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
    if any(k in view for k in ("evidence_review", "narrowed", "product_reference")):
        _audit_sources(data, approved, blind, links)
    for key, d in data.directions.items():
        require(d["links"] == links[key] and d["compare"].strip() and d["question"].strip(), "需求标准错配")
        shared = set.intersection(*[{r for uid in ids for r in data.standard(i, uid)["refs"]}
                                     for i, ids in enumerate(d["links"])])
        if key not in data.narrowed:
            require(shared and sorted(shared) == d["refs"], "需求原话与逐次标准不符")
    return data


def _audit_sources(data, approval, blind, links):
    """Reconstruct the two evidence paths independently, including discarded fragments."""
    view = data.view
    reference = view.get("product_reference", {})
    require(approval["blind"] == fingerprint(reference) and reference["evidence"] == data.source.checksum,
            "产品反查版本不符")
    passages = data.source.passages()
    audit = view.get("evidence_review", {})
    require(data.narrowed.keys() <= data.directions.keys() and data.narrowed.keys() <= audit.keys()
            and audit.keys() <= links.keys(), "回查范围越界")
    for key, paths in links.items():
        citations = [{r for uid in ids for r in data.standard(i, uid)["refs"]} for i, ids in enumerate(paths)]
        common = set.intersection(*citations)
        if key not in audit:
            require(all(c == common for c in citations) and key not in view["pending"], "漏记回查原件")
            continue
        test = blind["tests"][key]
        slots = {passages[r][0] for r in test["refs"]}
        originals = {r: q for r, (slot, q) in passages.items() if slot in slots}
        require(originals.keys() == set(test["refs"]) and all(
            data.source.source["source_slots"][s]["kind"] == "selling_point" for s in slots)
            and audit[key] == dict(source=originals, slots=sorted(slots), shared=sorted(common),
                                   by_reading=[sorted(c) for c in citations],
                                   additional=sorted((set.union(*citations) & originals.keys()) - common)),
            "回查引用不是完整同栏原件")
        if key not in data.narrowed:
            continue
        entry = data.narrowed[key]
        proof = entry["support"]
        sid, rid = proof["point"], proof["product_need"]
        question = test["meaning"].strip()
        rejected = entry["original"]
        require(rejected["tentative"] and rejected["reason"] != "HOLD 未说明原因，保留待核"
                and question and question not in rejected["tentative"] and len(slots) == 1
                and all(len(ids) == 1 and not data.runs[i]["questions"][ids[0].split(".")[0]].get("scene")
                        for i, ids in enumerate(paths)), "收缩前提不符")
        def hits(rows, field):
            return {k for k, row in rows.items() if originals.keys() & set(row[field])}

        require(hits(blind["tests"], "refs") == {key} and hits(data.points, "basis") == {sid}
                and hits(reference["needs"], "refs") == {rid} and approval["coverage"][rid] == [sid],
                "存在竞争解释或未经批准的卖点")
        basis = originals.keys() & set(data.points[sid]["basis"])
        paths_back = [basis.intersection(c) for c in citations]
        anchors = set.intersection(*paths_back) or set.union(*paths_back)
        context_only = (basis & set(reference["needs"][rid]["refs"]) & set(audit[key]["additional"])) - anchors
        require(all(paths_back) and anchors.intersection(reference["needs"][rid]["refs"])
                and proof["context_only"] == sorted(context_only)
                and proof["by_reading"] == [sorted(c) for c in paths_back]
                and proof["anchors"] == sorted(anchors)
                and data.directions[key] == dict(question=question, compare=question, concern=None,
                                                task=None, scene=None, audience=[], links=paths, refs=sorted(anchors)),
                "收缩后的问题、证据或可比范围不符")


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
