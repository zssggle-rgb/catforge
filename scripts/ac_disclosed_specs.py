"""Associate same-model advertising statements with specifications quoted in existing source pages."""

import json
import re
from collections import defaultdict

from export_ac_gbrain_facts import literal


LABELS = {"circulation-airflow":"室内循环送风量", "fresh-airflow":"室外新风量",
          "panel-finish":"面板覆层或表面工艺", "panel-material":"面板材质",
          "panel-color":"面板颜色", "outlet-design":"风口造型"}
FLOW = re.compile(r"(?<![\d.,])\d+(?:[,，]\d{3})*(?:\.\d+)?(?:[~～–—至-]\d+(?:\.\d+)?)?\s*(?:m[³3]|立方米)\s*(?:[/／]\s*(?:h|小时)|每小时)", re.I)
FRESH = re.compile(r"新风(?!道|尚|格)|换气量|引入室外空气")
CIRC = re.compile(r"循环风量|循环送风|室内送风量|送风量|柜机(?:级|般)?(?:超?大)?风量|柜级.{0,4}风量|(?:超|澎湃)?大风量|风量强劲")
PART = re.compile(r"面板")
PANEL = {
    "panel-finish":re.compile(r"(?:PET|PVC|IMD|IML|AG|UV)[\u4e00-\u9fff]{0,4}(?:覆膜|涂层|拉丝)|喷砂|拉丝(?:覆膜|纹理|工艺)|(?:钢琴|汽车级)烤漆|磨砂(?:工艺|处理)|镜面(?:级)?抛光", re.I),
    "panel-material":re.compile(r"(?:钢化玻璃|微晶玻璃|玻璃|亚克力|PMMA|铝合金|不锈钢|ABS)(?=材质(?:的)?面板|面板)|(?<=面板采用)(?:钢化玻璃|微晶玻璃|玻璃|亚克力|铝合金|ABS)", re.I),
    "panel-color":re.compile(r"(?:月岩灰|极地白|陶瓷白|珠光白|奶油白|云朵白|珍珠白|皓月白|玉石白|曜石黑|香槟金|纯白|雪白|瓷白|白色|灰色|黑色|银色)(?=色?面板|色?外观|色?机身)"),
    "outlet-design":re.compile(r"(?:星芒式|隐藏式|隐形|环形|U型|U形|贯穿式|悬浮式|双翼式)(?:新风口|出风口|送风口)", re.I),
}


def extract_specs(claim, sentences):
    """Return exact source spans; keep the full quotation for conditions and units."""
    result = defaultdict(list)
    slot_text = claim["title"] + "。" + claim["description"]
    fresh_context = bool(FRESH.search(slot_text))
    for key,start,text in sentences(claim):
        for match in FLOW.finditer(text):
            left = re.split("[，,；;。]",text[:match.start()])[-1]
            right = re.split("[，,；;。]",text[match.end():],maxsplit=1)[0]
            adjacent = (left[-14:] + " " + right[:14]).strip()
            if re.search(r"洁净空气量|CADR|净化量|净化风量|除醛量|排风量",adjacent,re.I):
                continue
            if re.search(r"循环风量|循环送风量",adjacent):
                kind = "circulation-airflow"
            elif FRESH.search(adjacent):
                kind = "fresh-airflow"
            elif fresh_context and re.search(r"风量|孔径|扩孔",adjacent) and "循环" not in slot_text:
                kind = "fresh-airflow"
            elif CIRC.search(adjacent) and not fresh_context:
                kind = "circulation-airflow"
            elif "孔径" in text and "新风安装" in text and "循环" not in text:
                kind = "fresh-airflow"
            else:
                continue
            result[kind].append((key,start,text,match.start(),match.group()))
        for kind, pattern in PANEL.items():
            if kind != "outlet-design" and not PART.search(text):
                continue
            for match in pattern.finditer(text):
                # Finishes on fan blades or trim refer to a different component.
                clause = re.split(r"[，,。；;]",text[:match.start()])[-1] + text[match.start():].split("，")[0]
                if kind == "panel-finish" and "面板" not in clause and not (
                    "面板" in text[max(0,match.start()-15):match.start()] and "覆膜" in match.group()
                ):
                    continue
                result[kind].append((key,start,text,match.start(),match.group()))
    return result


def build_disclosures(code, period, claims, sentences):
    specs = defaultdict(lambda: defaultdict(list))
    for slot,claim in claims.items():
        for kind, values in extract_specs(claim,sentences).items():
            for key,start,quote,offset,raw in values:
                specs[kind][slot].append({"source_part":key,"start":start,"quote":quote,
                                           "value_start":start+offset,"raw_value":raw})
    pages = {}
    for kind, sources in specs.items():
        rows = []
        for slot,c in sorted(claims.items()):
            if slot in sources:
                evidence = [{"source_part":e["source_part"],"start":e["start"],"quote":e["quote"]} for e in sources[slot]]
                targets = [slot]
            elif kind in ("circulation-airflow","fresh-airflow"):
                search = CIRC if kind == "circulation-airflow" else FRESH
                evidence = [{"source_part":k,"start":i,"quote":t} for k,i,t in sentences(c) if search.search(t)
                            and (kind != "circulation-airflow" or not FRESH.search(t) or "循环风量" in t)
                            and (kind != "fresh-airflow" or re.search(r"风量|换气量|孔径",t))]
                targets = sorted(sources)
            else:
                continue
            if evidence:
                rows.append({"slot":slot, "evidence_id":c["evidence_id"], "evidence":evidence,
                             "spec_slots":targets, "role":"本槽原文披露" if slot in sources else "本款其他卖点的规格参照",
                             "reason":f"按同一型号的{LABELS[kind]}关联；各标称值分别保留出处及原句中的工况、安装条件。"})
        prefix = f"{period}-{code.lower()}"
        slug = f"analysis/ac-claim-spec-{prefix}-{kind}"
        title = f"{code} · {period} · {LABELS[kind]}在本款卖点中的原文"
        targets = [f"sources/ac-sku-{code.lower()}"] + [f"sources/ac-claim-{prefix}-slot{r['slot']}" for r in rows]
        meta = {"type":"analysis","title":title,"record_kind":"ac_claim_disclosed_spec_relations",
                "project_id":"catforge-test","category_code":"AC","model_code":code,"period":period,
                "parameter_field":kind,"version":"ac-disclosed-spec-v1","review_status":"test_only"}
        front = "\n".join(f"{k}: {json.dumps(v,ensure_ascii=False)}" for k,v in meta.items())
        md = f"---\n{front}\n---\n\n# {title}\n\n参数出处为同款宣传原文。\n\n"
        md += "\n".join(f"- [[{t}]]" for t in targets)
        md += "\n\n```json\n" + literal({"model_code":code,"spec":kind,"source_type":"manufacturer_statement",
                                        "spec_sources":dict(sources),"relations":rows}) + "\n```\n"
        pages[slug] = (md,targets,rows,dict(sources))
    return pages
