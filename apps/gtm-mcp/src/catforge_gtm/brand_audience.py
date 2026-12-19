"""CI-01 brand audience coverage from authorized, category-scoped CI-04 profiles."""

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Literal

from .catalog import MAX_OWN, Material, Product, ProductScope, Record, Selector, Text, known, normalized, require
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
    require(selectors, "所选品类的授权目录中没有该品牌，请核对品牌登记名称")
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


def read_brand_audience(snapshot: Snapshot, brand: str, *, version: str | None = None) -> BrandAudience:
    if not snapshot.catalog.grant.evidence or not snapshot.catalog.grant.own:
        raise PermissionError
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
