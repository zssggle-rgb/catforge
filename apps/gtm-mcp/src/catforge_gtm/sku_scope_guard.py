"""Quarantine disputed package contents and restrict model inferences to their actual subjects."""
from collections import defaultdict
import re


# A registration stating that an option is absent and copy describing that option may cover
# different configurations. Quarantine the dependent claims, never infer the actual delivery.
ACCESSORY = re.compile(r"套装|主机与副机|主副机|另购|搭配购买|拼装|选配|自由组合|(?:各|主|副|小|双|三|多)筒")
UNPROVED = re.compile(r"(?:原文|对手|对方|竞品|材料|资料|P\d+).{0,12}(?:[未没无仅只]|主要靠)|"
                      r"未提|未写|没有(?:明确|提|说明|给出)|未说明|未明确|这一半|主要靠|仅有|只回应|并未|只强调")
SIMULTANEOUS = re.compile(r"(?:能够|能|支持|可以|可)(?:共同|同时|一起)(?:用|开|启|运行|生效)|同档同时")
# Separate performance assertions from differences in declared specifications.
# Independent vendor claims are not a head-to-head result, even within a scenario.
OUTCOME_RANK = re.compile(r"更(?:稳|快|省|安静|持久|均匀|舒适|洁净|干净|流畅|耐用|有效|可靠)|"
                          r"得(?:更)?(?:快|稳|均匀|干净)|体验领先|效果(?:更好|优于)")
CONDITION = re.compile(r"能否|是否|核对|核实|验证|不承诺|暂不|不得")


def conflict_scope(claims, context):
    """Operate on the reported parameter label, independent of brand, field ID, or product code."""
    texts = {key: " ".join([*labels, statement, *passages])
             for key, (_, labels, statement, passages) in claims.items()}
    disputed, warnings = set(), defaultdict(list)
    for owner, view in (context or {}).items():
        local = {k: s for k, s in texts.items() if k.partition(".")[0] == owner}
        for label, value, _ in view.get("参数", ()):
            if not label.startswith("是否") or value not in {"无", "否", "不支持"}:
                continue
            feature = label.removeprefix("是否").removesuffix("功能")
            if len(feature) < 2:
                continue
            mention = re.compile(r"(?<!免)(?<!无)(?<!不支持)(?<!无需)(?<!不含)" + re.escape(feature))
            hits = [k for k, text in local.items() if mention.search(text)]
            if not hits:
                continue
            disputed.update(hits)
            disputed.update(k for k, text in local.items() if ACCESSORY.search(text))
            warnings[owner].append((feature, hits[0]))
    return disputed, dict(warnings)


# A graph label can describe the topic more broadly than the passage actually attached
# to this SKU. Do not extend a specification, warranty, temperature or level of automation.
QUALIFIER = re.compile(r"高温|低温|恒温|变频|定频|免费|包换|全自动|无需|免拆|免维护|零费用|更高|更低|全程")


def supported_text(proof, wording):
    passages = getattr(proof, "passages", ())
    if not passages:
        return wording
    if any(not any(term in line for line in passages) for term in QUALIFIER.findall(wording)):
        # Retain full sentences and their qualifications. Never borrow an adjacent SKU's text.
        return "。".join(dict.fromkeys(line.rstrip("。") for line in passages))
    return wording


def grounded_copy(row, facts):
    """Bind a generated label or restated benefit to its own underlying source."""
    result = scoped_copy(row, facts)
    fields = {"title": result.title, "judgment": result.judgment}
    changes = {}
    owners = defaultdict(set)
    for ref in row.refs:
        proof = facts[ref]
        for text in (proof.statement, *proof.features):
            value = text.rstrip("。")
            if value and any(value in content for content in fields.values()):
                owners[value].add(ref.partition(".")[0])
                exact = supported_text(proof, value)
                if value != exact:
                    changes.setdefault(value, set()).add(exact)
    if not changes:
        return result
    pattern = re.compile("|".join(map(re.escape, sorted(changes, key=len, reverse=True))))

    def replace(match):
        values = changes[match.group()]
        if len(values) == 1 and len(owners[match.group()]) == 1:
            return next(iter(values))
        return "相应功能的适用条件需分款确认"

    return result.model_copy(update={k: pattern.sub(replace, v) for k, v in fields.items()})


def scoped_copy(row, facts):
    """A missing reference or two different feature names prove neither absence nor co-use."""
    if row.kind not in ("取舍", "专题", "定位", "行动", "组合"):
        return row
    own = [facts[k].statement.rstrip("。") for k in row.refs if k.startswith("P0.")]
    peers = [k for k in row.refs if not k.startswith("P0.")]
    paired = "。".join(k.partition(".")[0] + "提出" + facts[k].statement.rstrip("。") for k in peers)
    if row.kind == "组合":
        # The two pairings are known separately. Do not let a free paraphrase reassign
        # a third rival's feature to this alternative or claim that both modes coexist.
        left = "、".join(dict.fromkeys(f for k in row.refs if k.startswith("P0.") for f in facts[k].features))
        right = "、".join(dict.fromkeys(f for k in peers for f in facts[k].features))
        return row.model_copy(update=dict(judgment=peers[0].partition(".")[0] + "可对照" + right +
                                          "。应分项看效果，再确认同一配置下能否连续使用。",
                                          title=left or row.title))
    text = row.judgment
    ranking = row.kind in ("取舍", "专题") and peers and own and any(
        OUTCOME_RANK.search(part) and not CONDITION.search(part) for part in re.split("[。！？]", text))
    if ranking or UNPROVED.search(text) or SIMULTANEOUS.search(text) and not CONDITION.search(text):
        if row.kind == "行动":
            text = "若同一使用条件下确实能减少人工操作"
        else:
            text = "本款提出" + "。".join(own) + "。" + paired + "。"
    action = row.action
    if SIMULTANEOUS.search(action) and not CONDITION.search(action):
        action = "分开演示各项功能，取得同一配置下的运行记录后再决定是否合并宣传。"
    return row.model_copy(update=dict(judgment=text, action=action))
