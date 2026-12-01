"""Read reviewed SKU-to-node evidence, restricted to the current battlefield."""

import re
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

from ac_allocation.inputs import digest
from ac_allocation.positioning import FIELDS, fragments
from .entries import PurchaseEvidence


@dataclass
class Profile:
    tasks: set[str]
    audiences: set[str]
    scenes: set[str]
    concerns: set[str]
    claims: dict[str, tuple[float, str]]
    flags: list[str] = field(default_factory=list)
    membership_refs: list[str] = field(default_factory=list)
    units: float | None = None
    volume_points: float | None = None
    purchases: dict[str, list[PurchaseEvidence]] = field(default_factory=dict)
    direction_nodes: dict = field(default_factory=dict)
    direction_claims: dict = field(default_factory=dict)
    admitted_channels: tuple | None = None

    def for_directions(self, codes):
        if not self.direction_nodes:
            return self

        def names(kind):
            return {n for code in codes for n in self.direction_nodes[code][kind]}

        claims = {}
        for code in sorted(codes):
            for topic, grade in self.direction_claims[code].items():
                if topic not in claims or grade[0] > claims[topic][0]:
                    claims[topic] = grade
        return replace(
            self,
            audiences=names("目标客群"),
            scenes=names("场景"),
            concerns=names("关注点"),
            claims=claims,
        )


STRONG = {
    "reach": r"一机.{0,6}(?:两厅|双厅|两室|多房间)|长进深|客餐一体|客餐厅连通|"
    r"\d+(?:\.\d+)?\s*(?:米|m(?![²³a-z]))(?:超|大|远|长|强力|立体|广角|柔|距离|劲|程|直达|广域|覆盖|送风){1,10}|"
    r"(?:送风距离|送风最远|远距送风)(?:可达|达|为|约|≥)?\s*\d+(?:\.\d+)?\s*(?:米|m)",
    "distribution": r"广角|广域|环抱|环绕|立体送风|立体扫风|均匀|均温|上下.{0,5}(?:左右|扫风)|[四七八多]向|四维控风|分区送风|全域|分布|双向送风|分段控风",
    "wind-feel": r"防(?:冷风)?直吹|避免(?:冷风)?直吹|避人|避直吹|不直吹|无直吹|不吹人|不吹头|无风感|微[孔风].{0,5}柔风|柔风.{0,5}微孔|避风|风绕人",
    "environments": r"商居|商住|商用(?:空间|场所|环境|与|及|空调|柜机)|商铺|门店|店铺|办公场所|办公空间|办公营业|办公室|写字楼|经营场所|营业场所|餐饮店|餐馆|商超|临街店",
}
SLOT = re.compile(r"model_point_comparison:(\d+):slot(\d+)")
SKU_HEADER = re.compile(r"^## \[\[sources/ac-sku-(ac\d+)\]\]")


def checked_page(directory: Path, manifest: dict, slug: str) -> str:
    path = directory / "pages" / (slug + ".md")
    if digest(path) != manifest["pages"][slug]:
        raise ValueError(f"page fingerprint mismatch: {slug}")
    return path.read_text(encoding="utf-8")


def read_claims(directory, manifest, period, row_ids):
    by_sku = defaultdict(lambda: defaultdict(list))
    prefix = f"analysis/ac-claim-evidence-{period}-"
    for slug in sorted(manifest["pages"]):
        if not slug.startswith(prefix):
            continue
        topic = slug[len(prefix) :].rsplit("-", 1)[0]
        sku = None
        for line in checked_page(directory, manifest, slug).splitlines():
            header = SKU_HEADER.match(line)
            if header:
                sku = header[1].upper()
            elif line.startswith("- [["):
                match = SLOT.search(line)
                if sku not in row_ids or not match or row_ids[sku] != match[1]:
                    raise ValueError(
                        f"claim evidence points to wrong row: {slug}: {line}"
                    )
                by_sku[sku][topic].append(int(match[2]))
    return by_sku


def demand_nodes(text):
    result = {}
    pattern = r"^## (任务|场景|关注点) · ([^\n]+)\n(.*?)(?=^## |\Z)"
    for kind, name, section in re.findall(pattern, text, re.M | re.S):
        result[kind, name] = set(
            re.findall(r"^- (.*?) · (?:原文直接支持|本款联合推导)", section, re.M)
        )
    return result


def claim_grades(row, linked, nodes, commercial, grades_by_source=None):
    slots = {
        n: "。".join(filter(None, (row.get(k + "标题"), row.get(k + "说明"))))
        for n, k in enumerate(FIELDS, 1)
    }
    candidates = {topic: set(indices) for topic, indices in linked.items()}
    if commercial:
        candidates["environments"] = set(slots)
    cross_room = any(
        "两个厅或房间" in leaf for leaves in nodes.values() for leaf in leaves
    )
    if cross_room:
        for n, value in slots.items():
            if re.search(
                r"一机.{0,5}(两厅|双厅|两室|多房间)|客餐一体|客餐厅连通", value
            ):
                candidates.setdefault("reach", set()).add(n)
    grades = {}
    for topic, indices in candidates.items():
        for n in sorted(indices):
            text = slots[n]
            if not text:
                continue
            ref = f"model_point_comparison:{row['原表行ID']}:slot{n}"
            grade = 1.0
            if topic in STRONG:
                clauses = [
                    c for phrase in fragments(text) for c in re.split("[，,]", phrase)
                ]
                if topic == "environments":
                    clauses = [
                        c
                        for c in clauses
                        if not re.search(r"居家办公|办公室般|办公室一样|家庭办公室", c)
                    ]
                if not any(re.search(STRONG[topic], c, re.I) for c in clauses):
                    if topic == "environments" or (
                        topic == "wind-feel"
                        and not re.search(
                            r"柔风|软风|舒风|舒适风|风感|无感|轻柔|避风", text
                        )
                    ):
                        continue
                    grade = 0.5
            if grades_by_source is not None:
                grades_by_source[topic, ref] = grade
            if topic not in grades or grade > grades[topic][0]:
                grades[topic] = (grade, ref)
    return grades


def build_profile(
    scope, nodes, audience, grades, allocation, purchases, grades_by_source=None
):
    def names(kind):
        return {item["name"] for item in scope[kind]}

    approved = {
        leaf for (kind, _), leaves in nodes.items() if kind == "任务" for leaf in leaves
    }
    tasks = {
        t for proofs in purchases.values() for proof in proofs for t in proof.tasks
    }
    if not tasks <= approved:
        raise ValueError("购买理由引用了未入本款需求图谱的任务")
    audience_names = {
        x["name"]
        for x in scope["目标客群"]
        if x["slug"].split("ac-audience-")[-1] in audience
    }
    topics = {x["slug"].split("ac-claim-topic-")[-1] for x in scope["卖点"]}
    direction_nodes = {}
    direction_claims = {}
    prefixes = {
        "场景": "ac-demand-scene-",
        "关注点": "ac-demand-concern-",
        "目标客群": "ac-audience-",
        "卖点": "ac-claim-topic-",
    }
    for code, proofs in purchases.items():
        if proofs[0].graph_hits is None:
            continue
        direction_nodes[code] = {}
        direction_claims[code] = {}
        for proof in proofs:
            for topic, refs in proof.graph_hits.get("卖点", {}).items():
                for ref in refs:
                    grade = grades_by_source.get((topic, ref))
                    current = direction_claims[code].get(topic)
                    if grade is not None and (current is None or grade > current[0]):
                        direction_claims[code][topic] = (grade, ref)
        for kind, prefix in prefixes.items():
            codes = {
                n.lower() for proof in proofs for n in proof.graph_hits.get(kind, {})
            }
            direction_nodes[code][kind] = sorted(
                {
                    (n["slug"].split(prefix)[-1] if kind == "卖点" else n["name"])
                    for n in scope[kind]
                    if n["slug"].split(prefix)[-1] in codes
                }
            )
    profile = Profile(
        tasks,
        audience_names,
        {name for kind, name in nodes if kind == "场景"} & names("场景"),
        {name for kind, name in nodes if kind == "关注点"} & names("关注点"),
        {t: info for t, info in grades.items() if t in topics},
        allocation["evidence"]["flags"] if allocation else [],
        sorted({p.source for proofs in purchases.values() for p in proofs}),
        round(allocation["expected_units"], 4) if allocation else None,
        purchases=purchases,
        direction_nodes=direction_nodes,
        direction_claims=direction_claims,
    )
    return profile.for_directions(purchases)
