"""Produce relation-only GBrain pages from an export of existing AC source pages."""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from export_ac_gbrain_facts import IDENTITY_FIELDS, PARAMETERS, SLOTS, literal
from ac_disclosed_specs import LABELS, build_disclosures


VERSION = "ac-claim-parameter-v1"
EMPTY = {"", "-", "—", "null", "none", "未知"}
FONT = str.maketrans("一二两三四五六．", "1223456.")


def known(value):
    return value is not None and str(value).strip().lower() not in EMPTY


def load_rules():
    return [{**r, "regex": re.compile(r["pattern"], re.I)} for r in
            json.loads(Path(__file__).with_name("ac_parameter_rules.json").read_text())]


def sentences(claim):
    for key in ("title", "description", "tag"):
        for m in re.finditer(r"[^。！？；;\n]+[。！？；;]?", claim[key] or ""):
            yield key, m.start(), m.group()


def positive(text, match):
    prefix = re.split(r"[，,、：:；;。]", text[:match.start()])[-1]
    return not re.search(r"(?:不支持|不具备|未配备|没有|不含|不带|缺少|(?:告别|相比|区别于|突破|相较于|超越)(?:传统|普通))[^，,。]{0,12}$", prefix)


def assess(rule, raw, sentence, hit):
    kind, field, word = rule["kind"], rule["field"], hit.group()
    role, reason = "能力背景", rule["reason"]
    if kind == "feature":
        role = "对应功能"
        if field == "fresh_ac" and sentence[hit.end():].startswith("口"):
            role = "相关部件"
        elif field == "fresh_ac" and re.search(r"(?:控制|操控|调节)[^，。；]{0,18}$", sentence[:hit.start()]):
            role = "被控制的功能"
        if field == "intelligent_voice":
            role = "控制方式"
        if field == "ai_wifi" and not re.search(r"wi[‐‑–-]?fi", word, re.I):
            role = "联网控制背景"
        if raw != "是":
            return "来源待核", f"原句提到「{word}」（{role}），本款{rule['label']}登记为「{raw}」。需核对字段范围、实现部件或来源分歧。"
    elif kind == "drive":
        if word in ("变频", "定频"):
            # A fan motor can be variable-speed on a fixed-speed appliance.
            component = re.search(r"(?:电机|风机|风扇)", sentence[max(0,hit.start()-3):hit.end()+5])
            role = "部件调速背景" if component else ("规格对应" if raw == word else "来源待核")
        else:
            role = "调速机制背景"
    elif kind == "size":
        def size(s):
            return re.sub(r"\s+", "", s.translate(FONT).upper().replace("P", "匹")).replace("1匹半", "1.5匹")
        if size(word) == size(raw):
            role = "规格对应"
        elif re.sub("[大小]|及以上","",size(word)) == re.sub("[大小]|及以上","",size(raw)):
            role = "匹数分档相关"
        else:
            role = "匹数口径待核"
    elif kind == "efficiency":
        grade = re.search(r"(超|新)?([一二三四五12345])级能效|能效(?:等级)?(?:达到|为)?(新)?([一二三四五12345])级", sentence)
        if grade:
            qualifier = grade[1] or grade[3]
            level = (grade[2] or grade[4]).translate(FONT)
            role = "等级口径待核" if qualifier == "超" or level not in raw.translate(FONT) else "等级对应"
    elif kind == "mode":
        if ("单冷" in word and raw != "单冷") or (raw == "单冷" and re.search(r"暖|制热|热风|速热", sentence)):
            role = "模式口径待核"
        else:
            role = "运行模式"
    elif kind == "form":
        role = "形态对应" if ("挂" in word) == ("挂" in raw) else "形态口径待核"
    elif kind == "product":
        features = ("挂","柜","冷暖","单冷","定频","变频")
        role = "组合分档对应" if all(x in raw for x in features if x in word) else "组合分档待核"
    elif kind == "capacity":
        measure = "制冷量" if field == "conpacity" else "制热量"
        rated = re.search(r"额定" + measure + r"(?:为|达|达到|高达|约|[:：])?\s*(\d+(?:\.\d+)?)\s*(kW|W|千瓦|瓦)(?!时)", sentence, re.I)
        if rated:
            watts = float(rated[1]) * (1000 if rated[2].lower() in ("kw", "千瓦") else 1)
            role = "额定数值对应" if raw.replace(".", "", 1).isdigit() and watts == float(raw) else "额定数值待核"
        elif raw == "0":
            role = "额定值待核"
    return role, f"「{word}」与本款{rule['label']}相关。{reason}"


def read_facts(path, period):
    with path.open(encoding="utf-8") as source:
        return _read_facts(source, period)


def _read_facts(source, period):
    params, claims, snapshots = {}, defaultdict(dict), {}
    seen = set()
    for line in source:
        record = json.loads(line)
        slug = record["slug"]
        if slug in seen:
            raise ValueError(f"Duplicate source {slug}")
        seen.add(slug)
        obj = json.loads(record["body"].split("```json\n", 1)[1].split("\n```", 1)[0])
        if slug.startswith(f"sources/ac-params-{period}-"):
            code = obj["raw"]["model_code"]
            expected = f"sources/ac-params-{period}-{code.lower()}"
            if obj["table"] != "public.kt_dim":
                raise ValueError(slug)
            params[code] = obj["raw"]
        elif slug.startswith(f"sources/ac-facts-{period}-"):
            code = obj["model_code"]
            expected = f"sources/ac-facts-{period}-{code.lower()}"
            snapshots[code] = obj
        else:
            code, slot = obj["model_code"], obj["slot"]
            expected = f"sources/ac-claim-{period}-{code.lower()}-slot{slot}"
            if slot not in SLOTS or obj["period"] != period or obj["table"] != "public.model_point_comparison":
                raise ValueError(slug)
            claims[code][slot] = obj
        if not re.fullmatch(r"AC\d+", code) or slug != expected:
            raise ValueError(f"Invalid source identity {slug}")
    if not params or params.keys() != claims.keys() or params.keys() != snapshots.keys():
        raise ValueError("Snapshot, parameter and claim SKU sets differ")
    for code, snapshot in snapshots.items():
        supplied = snapshot["manufacturer_statements"]
        slots = supplied["slots"]
        if params[code] != snapshot["parameter_record"]["raw"] or len(slots) != len(claims[code]):
            raise ValueError(f"Incomplete or changed source {code}")
        for slot in slots:
            c = claims[code][slot["slot"]]
            if c["row_id"] != supplied["row_id"] or any(c[k] != v for k,v in slot.items()):
                raise ValueError(f"Source text differs {code} slot{slot['slot']}")
    return params, claims


def match_claim(c, params, rules):
    hits = defaultdict(list)
    series = params["three_series_brand"]
    for key, start, sentence in sentences(c):
        if known(series) and len(series.strip()) >= 2:
            # A series name such as “省电” can also be an ordinary adjective.
            markers = [re.escape(series) + r"(?:系列|款)", r"(?:系列名为|系列名称为)" + re.escape(series)]
            brand = params.get("sub_brand_name") or params.get("brand_name")
            if known(brand):
                markers.append(re.escape(brand) + r"\s*" + re.escape(series))
            if re.search("|".join(markers), sentence, re.I):
                hits["three_series_brand"].append({"source_part":key,"start":start,"quote":sentence,
                    "matched":series,"role":"系列名称对应","reason":f"本款文案以品牌或系列标记指认参数表所列系列「{series}」。"})
        for rule in rules:
            field = rule["field"]
            raw = params[field]
            if not known(raw):
                continue
            for match in rule["regex"].finditer(sentence):
                if not positive(sentence, match):
                    continue
                tail = sentence[match.end():match.end()+8]
                if field == "if_sus" and re.match(r"(?:般|级|平替|替代|风量|性能边界|的局限|送风局限)",tail):
                    continue
                if field in ("conpacity","hot_value") and re.match(r"(?:的)?(?:需求|诉求)",tail):
                    continue
                role, reason = assess(rule, raw, sentence, match)
                entry = {"source_part":key, "start":start, "quote":sentence,
                         "matched":match.group(), "role":role, "reason":reason}
                if not any((e["source_part"], e["start"], e["role"]) == (key,start,role) for e in hits[field]):
                    hits[field].append(entry)
    return hits


def render(period, code, field, value, rows):
    prefix = f"{period}-{code.lower()}"
    slug = f"analysis/ac-claim-param-{prefix}-{field.replace('_','-')}"
    title = f"{code} · {period} · {field} 与本款卖点"
    links = [f"sources/ac-params-{prefix}", "sources/ac-field-" + field.replace("_","-")]
    links.extend(row["claim_page"] for row in rows)
    headers = {"type":"analysis", "title":title, "record_kind":"ac_claim_parameter_relations",
               "project_id":"catforge-test", "category_code":"AC", "period":period, "version":VERSION,
               "review_status":"test_only", "model_code":code, "parameter_field":field}
    front = "\n".join(f"{k}: {json.dumps(v,ensure_ascii=False)}" for k,v in headers.items())
    md = f"---\n{front}\n---\n\n# {title}\n\n本款参数 [[{links[0]}]]，字段 [[{links[1]}]]。\n\n"
    for row in rows:
        md += f"卖点槽位 {row['slot']} [[{row['claim_page']}]]\n\n"
    md += "```json\n" + literal({"parameter_field":field, "parameter_raw_value":value,
                                  "parameter_page":links[0], "relations":rows}) + "\n```\n"
    return slug, md, links


def build(source, period, out, expect_skus=None):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Invalid period")
    params, claims = read_facts(source, period)
    if expect_skus is not None and len(params) != expect_skus:
        raise ValueError("Unexpected SKU count")
    out.mkdir(parents=True, exist_ok=True)
    root = out / "pages"
    if root.exists():
        raise ValueError("Choose a new output directory")
    pages = root / "analysis"
    pages.mkdir(parents=True)
    rules = load_rules()
    summary = Counter(skus=len(params))
    expected = {}
    with (out/"relations.csv").open("w", encoding="utf-8-sig", newline="") as detail, (out/"coverage.csv").open("w", encoding="utf-8-sig", newline="") as audit, (out/"disclosures.csv").open("w", encoding="utf-8-sig", newline="") as extra:
        export, coverage = csv.writer(detail), csv.writer(audit)
        disclosures = csv.writer(extra)
        disclosures.writerow(["型号编码","卖点槽位","卖点原句","参数","原值","规格出处槽位","规格原句","关联理由"])
        export.writerow(["型号编码","原表行","卖点槽位","证据ID","参数字段","参数原值","关联角色","原文栏","字符偏移","原句","关联理由"])
        coverage.writerow(["型号编码","事实类型","字段或槽位","原值或标题","参数表关联数","宣传规格关联数"])
        for code, param in sorted(params.items()):
            groups = defaultdict(list)
            linked_specs = Counter()
            for slug, (md,links,rows,values) in build_disclosures(code,period,claims[code],sentences).items():
                expected[slug] = links
                (root/(slug+".md")).write_text(md,encoding="utf-8")
                summary["disclosed_spec_pages"] += 1
                summary["disclosed_spec_relations"] += len(rows)
                for row in rows:
                    linked_specs[row["slot"]] += 1
                    for spec_slot in row["spec_slots"]:
                        for item in values[spec_slot]:
                            disclosures.writerow([code,row["slot"],row["evidence"][0]["quote"],
                                LABELS[slug.split(code.lower()+"-")[1]],item["raw_value"],spec_slot,item["quote"],row["reason"]])
            for slot,c in sorted(claims[code].items()):
                hits = match_claim(c, param, rules)
                coverage.writerow([code,"卖点",slot,c["title"],len(hits),linked_specs[slot]])
                summary["claims"] += 1
                summary["linked_claims"] += bool(hits)
                summary["claims_with_any_relation"] += bool(hits or linked_specs[slot])
                for field, evidence in hits.items():
                    claim_page = f"sources/ac-claim-{period}-{code.lower()}-slot{slot}"
                    groups[field].append({"slot":slot, "row_id":c["row_id"], "claim_page":claim_page,
                                          "evidence_id":c["evidence_id"], "evidence":evidence})
                    for e in evidence:
                        export.writerow([code,c["row_id"],slot,c["evidence_id"],field,param[field],
                                         e["role"],e["source_part"],e["start"],e["quote"],e["reason"]])
                    summary["relations"] += 1
                    summary["review_relations"] += any("待核" in e["role"] for e in evidence)
            summary["linked_skus"] += bool(groups)
            for field in PARAMETERS:
                if field not in IDENTITY_FIELDS:
                    coverage.writerow([code,"参数",field,param[field],len(groups.get(field,())),0])
            for field, rows in groups.items():
                slug, md, links = render(period,code,field,param[field],rows)
                (root/(slug+".md")).write_text(md,encoding="utf-8")
                expected[slug] = links
    summary["relation_pages"] = len(expected)
    summary["graph_links"] = sum(map(len,expected.values()))
    result = {"summary":dict(summary),"links":expected}
    (out/"manifest.json").write_text(json.dumps(result,ensure_ascii=False),encoding="utf-8")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--period", required=True)
    ap.add_argument("--expect-skus", type=int)
    print(json.dumps(build(**vars(ap.parse_args()))["summary"]))
