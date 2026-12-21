"""Read one verified pair of profiles. Keep source, context and decision signals separate."""

from dataclasses import dataclass
from typing import TypedDict

from analysis import require
from link_inputs import Inputs, load_inputs
from link_review import confirmed_subset, review as review_links
from product_material import fingerprint, material, pinned


@dataclass(frozen=True)
class Case:
    inputs: Inputs
    links: dict

    @property
    def seal(self):
        return fingerprint([self.inputs.seal, self.links])

    @property
    def rows(self):
        return self.links["rows"]

    def responses(self, key, role="直接回应"):
        return {sid: e for sid, e in self.rows[key]["edges"].items() if e["role"] == role}

    def sources(self, key):
        return sorted({r for e in self.responses(key).values() for r in e["anchors"]})

    def lead(self, key):
        return sorted({r for s in self.responses(key) for r in self.inputs.points[s]["lead"]})

    def context(self, key):
        d = self.inputs.directions[key]
        return dict(购买问题=d["question"], 用户任务=d.get("task"), 目标客群=d.get("audience", []),
                    使用场景=d.get("scene"), 关注点=d.get("concern"), 比较指标=d["compare"])

    def support(self, key):
        return dict(直接回应卖点=sorted(self.responses(key)), 比较前提卖点=sorted(self.responses(key, "比较前提")),
                    补充卖点=sorted(self.responses(key, "补充依据")), 原文依据=self.sources(key),
                    定位依据=self.lead(key), 回应产品分组=sorted({g for e in self.responses(key).values()
                                                      for g in e["group_ids"]}))


def load_case(args):
    data = load_inputs(material(args), args.bundle, args.bundle_sha)
    links = pinned(args.links, args.links_sha)
    blind = pinned(args.link_reference, args.link_reference_sha)
    verdict = pinned(args.link_verdict, args.link_verdict_sha)
    if set(links) == {"proposals"}:
        require(confirmed_subset(data, links["proposals"], blind) == verdict, "部分关联未通过原件复核")
        return Case(data, verdict)
    require(verdict == review_links(data, links, blind) and verdict["passed"], "第四组关联证据未通过复验")
    return Case(data, links)


class Reading(TypedDict):
    text: str
    constrained: bool


def form(raw, keys):
    if isinstance(raw, dict) and set(raw) == {"form"}:
        raw = raw["form"]
    require(isinstance(raw, dict) and raw.keys() == set(keys), "逐方向填写 form，无法判断也要保留编号")
    return raw


def projection(case, key, text, status):
    """Only the short outcome is free text. Hypotheses always retain the original comparison."""
    proof = case.support(key)
    context = case.context(key)
    require(text and isinstance(text, str) and text.strip() and status in {"提名", "保留", "待核", "缺证"},
            "缺少定性理由或判断")
    require(bool(proof["直接回应卖点"]) == (status != "缺证"), "比较前提或补充不能代替直接回应")
    return dict(编号=key, 购买理由=text, 状态=status, **proof, **context)


def driver(reason):
    """A testable choice hypothesis. Supply-side evidence cannot establish actual choice."""
    return dict(编号="D-" + reason["编号"], 客户需求=reason["编号"], 名称=reason["购买理由"],
                比较指标=reason["比较指标"], 直接回应卖点=reason["直接回应卖点"],
                比较前提卖点=reason["比较前提卖点"], 目标客群=reason["目标客群"],
                使用场景=reason["使用场景"], 用户任务=reason["用户任务"], 原文依据=reason["原文依据"],
                提名依据="整款定位" if reason["定位依据"] else "限制下的收益",
                选择假设="在可比备选中，其他条件相近时，顾客是否更愿意选择能满足下述需要的产品？"
                     + reason["购买理由"],
                替代解释=("可能只是入围条件，满足后进一步改善未必改变选择。" if reason["定位依据"] else
                      "限制不成立时，顾客可能单独看重收益，兼顾两者未必改变选择。"),
                验证状态="候选，待跨款及顾客选择验证")
