"""CI-01 brand audience coverage from authorized, category-scoped CI-04 profiles."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from .catalog import MAX_OWN, Material, Product, ProductScope, Record, Selector, Text, known, normalized, require
from .categories import RoutingError
from .demand import Audience, ContextItem, Criterion, Target, read_consumer_demands
from .release import Snapshot, load_release
from .semantic import Edition


class Member(Record):
    product: Product
    role: Literal["own", "competitor"]
    originals: tuple[Material, ...]


class AudienceCase(Record):
    sku: Text
    question_node: Text
    question: Text
    factor: Text
    audience: Audience
    tasks: tuple[ContextItem, ...]
    criteria: tuple[Criterion, ...]


class LocalAudienceCase(Record):
    sku: Text
    question_node: Text
    criterion_node: Text
    local: Text
    name: Text


class TargetCoverage(Record):
    target: Target
    skus: tuple[Text, ...]


class AudienceCoverage(Record):
    audience: Target
    skus: tuple[Text, ...]
    cases: tuple[AudienceCase, ...]
    tasks: tuple[TargetCoverage, ...]
    concerns: tuple[TargetCoverage, ...]


class BrandAudience(Record):
    question_id: Literal["CI-01"] = "CI-01"
    method_version: Literal["1.0"] = "1.0"
    basis: Literal["authorized_category_models"] = "authorized_category_models"
    confidence: Literal["conditional"] = "conditional"
    version: Text
    scope: ProductScope
    brand: Text
    source_methods: dict[Text, Text]
    editions: dict[str, Edition]
    members: dict[Text, Member]
    audiences: tuple[AudienceCoverage, ...]
    local_audiences: tuple[LocalAudienceCase, ...]
    shared_tasks: dict[Text, tuple[Text, ...]]
    shared_concerns: dict[Text, tuple[Text, ...]]
    no_question_skus: tuple[Text, ...]
    no_common_audience_skus: tuple[Text, ...]
    unknown_brand_count: int
    buyer_profile_status: Literal["unavailable"] = "unavailable"

    def describe_audience(self, row: AudienceCoverage) -> str:
        shared = [t.target.name for t in row.tasks if t.target.code in self.shared_tasks]
        distinct = [t.target.name for t in row.tasks if t.target.code not in self.shared_tasks]
        shared_concerns = [c.target.name for c in row.concerns if c.target.code in self.shared_concerns]
        distinct_concerns = [c.target.name for c in row.concerns if c.target.code not in self.shared_concerns]
        return (f"涉及 {len(row.skus)} 款。"
                + (f"与其他已归类人群共同涉及{'、'.join(shared)}。" if shared else "")
                + (f"本次仅在此人群关联中记录{'、'.join(distinct)}。" if distinct else "")
                + ("通用任务关系待补。" if not row.tasks else "")
                + (f"共同关注点包括{'、'.join(shared_concerns)}。" if shared_concerns else "")
                + (f"当前资料中单独关联{'、'.join(distinct_concerns)}。" if distinct_concerns else ""))

    def text(self):
        covered = len(self.members) - len(self.no_common_audience_skus)
        lines = [
            f"{self.brand} · {self.scope.category_code} 服务人群画像",
            f"授权范围内 {len(self.members)} 款，其中 {covered} 款有通用客群依据。"
            f"{len(self.no_common_audience_skus)} 款缺通用客群依据，{len(self.no_question_skus)} 款缺选购问题。",
        ]
        lines.extend(row.audience.name + self.describe_audience(row) for row in self.audiences)
        if self.local_audiences:
            lines.append(f"另有 {len(self.local_audiences)} 条本款客群与标准的关系待归类。")
        if self.unknown_brand_count:
            lines.append(f"品类名单中有 {self.unknown_brand_count} 款品牌待核，暂未计入所选品牌。")
        lines.append("统计的是选购资料指向的机型覆盖，实际购买者构成待独立调查。")
        return "\n".join(lines)


def _matched_members(snapshot, brand):
    catalog = snapshot.catalog
    selectors, roles = [], {}
    unknown = 0
    for role, grant in (("own", catalog.grant.own), ("competitor", catalog.grant.competitors)):
        for sku in sorted(grant):
            name = known(catalog.view(sku).brand)
            if name is None:
                unknown += 1
            elif normalized(name.strip()) == normalized(brand):
                selectors.append(Selector(role=role, value=sku))
                roles[sku] = role
    if not selectors:
        # A missing name never reaches read_products and its release check.
        snapshot.check_current()
        raise RoutingError("所选品类的授权目录中没有该品牌，请核对品牌登记名称")
    return selectors, roles, unknown


def _target_coverage(links):
    targets, members = {}, defaultdict(set)
    for sku, common in links:
        targets[common.code] = common
        members[common.code].add(sku)
    return tuple(TargetCoverage(target=targets[code], skus=sorted(members[code])) for code in sorted(targets))


def _group_audience(tag, cases):
    tasks = _target_coverage((case.sku, common) for case in cases for task in case.tasks for common in task.tags)
    concerns = _target_coverage((case.sku, common) for case in cases for criterion in case.criteria
                                for response in criterion.responses for common in response.common)
    return AudienceCoverage(audience=tag, skus=sorted({case.sku for case in cases}), cases=cases,
                            tasks=tasks, concerns=concerns)


def _shared(groups, entries):
    support = defaultdict(list)
    for group in groups:
        for coverage in entries(group):
            support[coverage.target.code].append(group.audience.code)
    return {code: tuple(audiences) for code, audiences in sorted(support.items()) if len(audiences) > 1}


class AudienceExample(Record):
    model: Text
    case: AudienceCase
    original: Material | None
    task_node: Text | None
    task_tag: Text | None


class AudienceSignal(Record):
    group_index: int
    code: Text
    name: Text
    rank: int
    coverage: int
    breadth: Literal["broad", "repeated", "single"]
    remaining_support: int
    remaining_total: int
    overlap_with_leader: tuple[Text, ...]
    exclusive_skus: tuple[Text, ...]
    example: AudienceExample


class Contrast(Record):
    shared: Text | None
    left_only: Text | None
    right_only: Text | None


class AudiencePair(Record):
    left: Text
    right: Text
    overlap_skus: tuple[Text, ...]
    same_question_skus: tuple[Text, ...]
    tasks: Contrast
    concerns: Contrast


class CoverageComparison(Record):
    method_version: Literal["1.1"] = "1.1"
    total: int
    classified: int
    unclassified: int
    # The order used for pagination is part of the case pointer.
    roster: tuple[Text, ...]
    missing_models: dict[Text, Text]
    tag_buckets: dict[Text, tuple[Text, ...]]
    groups: tuple[AudienceSignal, ...]
    challenger_ceiling: int | None
    lead_at_risk: bool | None
    focus: tuple[Text, ...]
    pair: AudiencePair | None


def _representative(profile, group):
    weights = {t.target.code: len(t.skus) for t in group.tasks}

    def options():
        for case in group.cases:
            member = profile.members[case.sku]
            originals = {m.evidence_id: m for m in member.originals if m.kind == "audience_text"
                         and isinstance(m.value, str) and known(m.value)}
            # A generally available quote for this model is not a source for this local audience.
            original = next((originals[s] for s in sorted(case.audience.source_ids) if s in originals), None)
            for task in case.tasks or (None,):
                tag = min((t.code for t in task.tags), key=lambda c: (-weights[c], c), default=None) if task else None
                key = (original is None, -weights.get(tag, 0), task is None, not case.criteria,
                       case.sku, case.question_node, case.audience.local, task.node if task else "")
                yield key, AudienceExample(model=member.product.model, case=case, original=original,
                                           task_node=task.node if task else None, task_tag=tag)

    return min(options(), key=lambda option: option[0])[1]


def _contrast(left, right):
    a = {t.target.code: len(t.skus) for t in left}
    b = {t.target.code: len(t.skus) for t in right}
    shared = min(a.keys() & b.keys(), key=lambda c: (-min(a[c], b[c]), -a[c] - b[c], c), default=None)
    return Contrast(shared=shared,
                    left_only=min(a.keys() - b.keys(), key=lambda c: (-a[c], c), default=None),
                    right_only=min(b.keys() - a.keys(), key=lambda c: (-b[c], c), default=None))


def _pair(left, right):
    keys = {(c.sku, c.question_node) for c in left.cases}
    joint = {c.sku for c in right.cases if (c.sku, c.question_node) in keys}
    return AudiencePair(left=left.audience.code, right=right.audience.code,
                        overlap_skus=sorted(set(left.skus).intersection(right.skus)),
                        same_question_skus=sorted(joint), tasks=_contrast(left.tasks, right.tasks),
                        concerns=_contrast(left.concerns, right.concerns))


def _focus_groups(groups, names):
    selected = []
    for name in names:
        matches = [g for g in groups if name in (g.audience.code, g.audience.name)]
        require(len(matches) == 1 and matches[0] not in selected, "请指定不同且可唯一核对的客群名称或编码")
        selected.append(matches[0])
    if len(selected) == 2 or len(groups) < 2:
        return selected or groups
    first = selected[0] if selected else groups[0]
    rest = [g for g in groups if g is not first]
    tasks = {t.target.code for t in first.tasks}
    second = next((g for g in rest if {t.target.code for t in g.tasks} != tasks), rest[0])
    return [first, second]


def compare_audience_coverage(profile: BrandAudience, names: tuple[str, ...] = ()) -> CoverageComparison:
    """Evaluate product coverage before slicing cases. Missing models remain in the denominator."""
    counts = Counter(sku for group in profile.audiences for sku in group.skus)
    missing = set(profile.no_common_audience_skus)
    total = len(profile.members)
    require(len(missing) == len(profile.no_common_audience_skus) and not missing.intersection(counts)
            and missing.union(counts) == set(profile.members) and set(profile.no_question_skus) <= missing
            and len(set(profile.no_question_skus)) == len(profile.no_question_skus), "品牌客群覆盖名单不一致")
    buckets = defaultdict(list)
    for sku in sorted(counts):
        buckets[str(counts[sku])].append(sku)
    indices = {g.audience.code: i for i, g in enumerate(profile.audiences)}
    require(len(indices) == len(profile.audiences), "客群编码重复")
    groups = sorted(profile.audiences, key=lambda g: (-len(g.skus), g.audience.code))
    rows = []
    for group in groups:
        require(group.cases and _group_audience(group.audience, group.cases) == group, "客群同题证据与覆盖不一致")
        for case in group.cases:
            require(group.audience in case.audience.tags and all(
                not c.local_audiences or case.audience.local in c.local_audiences for c in case.criteria
            ), "选择标准或客群不属于本题人群")
        n = len(group.skus)
        rank = rows[-1].rank if rows and rows[-1].coverage == n else len(rows) + 1
        broad = n - 1 >= 2 and 2 * (n - 1) > total - 1
        rows.append(AudienceSignal(
            group_index=indices[group.audience.code], code=group.audience.code, name=group.audience.name,
            rank=rank, coverage=n, breadth="broad" if broad else "single" if n == 1 else "repeated",
            remaining_support=n - 1, remaining_total=total - 1,
            overlap_with_leader=sorted(set(group.skus).intersection(groups[0].skus)),
            exclusive_skus=[s for s in group.skus if counts[s] == 1], example=_representative(profile, group)))
    focus = _focus_groups(groups, names)
    ceiling = (rows[1].coverage if len(rows) > 1 else 0) + len(missing) if rows else None
    return CoverageComparison(
        total=total, classified=len(counts), unclassified=len(missing), roster=tuple(profile.members),
        missing_models={s: profile.members[s].product.model for s in sorted(missing)}, tag_buckets=buckets,
        groups=rows, challenger_ceiling=ceiling, lead_at_risk=ceiling >= rows[0].coverage if rows else None,
        focus=[g.audience.code for g in focus], pair=_pair(*focus) if len(focus) == 2 else None)


def read_brand_audience(snapshot: Snapshot, brand: str, *, version: str | None = None) -> BrandAudience:
    if not snapshot.catalog.grant.evidence or not snapshot.catalog.grant.own:
        raise PermissionError
    require(version in (None, snapshot.version), "数据版本已切换")
    brand = brand.strip()
    require(bool(known(brand)), "需要品牌登记名称")
    selectors, roles, unknown = _matched_members(snapshot, brand)
    demand = {}
    for start in range(0, len(selectors), MAX_OWN):
        demand.update(read_consumer_demands(snapshot, selectors[start:start + MAX_OWN], version=version))
    first = next(iter(demand.values()))
    members, tags, cases = {}, {}, defaultdict(list)
    unmapped, no_questions, no_common = [], [], []
    for sku, profile in demand.items():
        members[sku] = Member(product=profile.product, role=roles[sku], originals=profile.originals)
        if not profile.needs:
            no_questions.append(sku)
        if not any(a.tags for n in profile.needs for a in n.audiences):
            no_common.append(sku)
        for need in profile.needs:
            for audience in need.audiences:
                criteria = tuple(c for c in need.criteria if not c.local_audiences or audience.local in c.local_audiences)
                item = AudienceCase(sku=sku, question_node=need.node, question=need.question,
                                    factor=need.factor, audience=audience, tasks=need.tasks, criteria=criteria)
                for tag in audience.tags:
                    tags[tag.code] = tag
                    cases[tag.code].append(item)
            mapped = {a.local for a in need.audiences if a.tags}
            for criterion in need.criteria:
                unmapped.extend(LocalAudienceCase(sku=sku, question_node=need.node, criterion_node=criterion.node,
                                                  local=local, name=name)
                                for local, name in sorted(criterion.local_audiences.items()) if local not in mapped)
    groups = tuple(_group_audience(tags[code], cases[code]) for code in sorted(tags))
    snapshot.check_current()
    scope = ProductScope(**first.scope.model_dump(include=set(ProductScope.model_fields)))
    return BrandAudience(version=first.version, scope=scope, brand=first.product.brand,
                         source_methods={first.question_id: first.method_version}, editions=first.editions,
                         members=members, audiences=groups, local_audiences=unmapped,
                         shared_tasks=_shared(groups, lambda group: group.tasks),
                         shared_concerns=_shared(groups, lambda group: group.concerns),
                         no_question_skus=no_questions, no_common_audience_skus=no_common,
                         unknown_brand_count=unknown)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--brand", required=True)
    parser.add_argument("--category", required=True)
    parser.add_argument("--version")
    parser.add_argument("--report", action="store_true")
    args = parser.parse_args()
    try:
        snapshot = load_release(args.release)
        require(snapshot.scope.category_code == args.category, "所选发布包与指定品类不一致")
        result = read_brand_audience(snapshot, args.brand, version=args.version)
    except PermissionError:
        parser.error("当前发布包没有该品类的品牌画像权限")
    except (OSError, ValueError):
        parser.error("品牌画像读取失败，请核对已授权发布包、品牌登记名、品类和版本")
    print(result.text() if args.report else result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
