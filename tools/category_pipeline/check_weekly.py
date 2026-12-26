"""Independent checks on the delivered text, with no JS decisions or model calls."""
import copy
import hashlib
import json
import re
import sys
from decimal import Decimal
from pathlib import Path


def require(condition, label):
    if not condition:
        raise ValueError(label)


def rate(rows, total, start, stop):
    def summed(seq):
        return sum(Decimal(r["units"]) for r in seq[start:stop])
    return summed(rows) * 100 / summed(total) if summed(total) else None


def price(rows):
    volume = sum(Decimal(r["units"]) for r in rows)
    return sum(Decimal(r["revenue"]) for r in rows) / volume if volume else None


def matches(number, target):
    if target is None:
        return number == "未知"
    if number == "未知":
        return False
    return abs(Decimal(number.rstrip("%元")) - target) <= Decimal("0.0050001")


def pair(text, x, y):
    found = re.search(r"([+-]?[\d.]+[%元]|未知)→([+-]?[\d.]+[%元]|未知)", text)
    return found and matches(found[1], x) and matches(found[2], y)


def reference_inputs(inputs, pairs):
    """An optional frozen two-product report is independent of the weekly hand-off."""
    if pairs is None:
        return inputs
    index = {}
    for peer, rows in pairs.items():
        for topic, body in rows:
            quotes = dict(re.findall(r"(我品|对方)资料写明「(.*?)」。", body))
            if len(quotes) != 2 or "暂不认定共同利益" in body:
                continue
            basis = ("P" if "部分重合" in body else
                     "D" if "双方均有依据" in body or "双方有相关依据" in body else "R")
            index.setdefault(peer, []).append(dict(left=quotes["我品"], right=quotes["对方"],
                                                   topic=topic, basis=basis))
    return {**inputs, "comparisons": index}


def audit_comparison(detail, left, right, inputs):
    """Look for counterevidence in the receipt, without reproducing the JS ranking."""
    peer = right["sku"]
    claims = [{s["evidence_id"]: s for s in side["sources"] if s["kind"] == "claim"}
              for side in (left, right)]
    axes = []
    for side in claims:
        index = {}
        for row in side.values():
            for link in row.get("links", ()):
                for code in link["axes"]:
                    index.setdefault(code, set()).add(row["value"])
        axes.append(index)
    # Pair-only references may be shown together but never transplanted into
    # a standalone marketing claim. A negative verdict overrides raw overlap.
    reviewed = (inputs.get("outcomes") or {}).get(peer, ())
    allowed = {}
    for r in reviewed:
        if r["match"] not in ("D", "P"):
            continue
        refs = [r["left"], r["right"]]
        if all(keys and set(keys) <= side.keys() for side, keys in zip(claims, refs)):
            pair = tuple("、".join(side[k]["value"] for k in keys) for side, keys in zip(claims, refs))
            label = inputs["axes"].get(r["axis"]) if r["axis"] else " / ".join(r["questions"])
            allowed.setdefault(pair, set()).add((label, r["match"]))
    for item in (inputs.get("comparisons") or {}).get(peer, ()):
        allowed.setdefault((item["left"], item["right"]), set()).add((item["topic"], item["basis"]))
    common = axes[0].keys() & axes[1].keys() & (inputs.get("axes") or {}).keys()
    shared = set() if reviewed else common
    labeled = re.search(r"本款「(.*?)」，对方「(.*?)」(?:。|$)", detail)
    q = labeled.groups() if labeled else tuple(re.findall("「([^」]+)」", detail))
    if not q:
        require("优劣待核" in detail, "缺比较状态")
        require(not (allowed or shared), "误报缺少双方原文")
        return
    require(len(q) == 2 and (q in allowed or all(any(s["value"] == v for s in side.values())
            for side, v in zip(claims, q))), "双方原文归属")
    related = {inputs["axes"][k] for k in common
               if q[0] in axes[0][k] and q[1] in axes[1][k]}
    labels = allowed.get(q, set())
    theme = re.search(r"(双方有据|部分重合|对照线索)【([^】]+)】", detail)
    if theme:
        name = theme[2]
        grade = {"双方有据": "D", "部分重合": "P", "对照线索": "R"}[theme[1]]
        require((name, grade) in labels or (grade == "R" and not reviewed and name in related),
                "主题或适用范围错误")
    elif "双方都讲" in detail:
        # Archived reports predate explicit comparison levels.
        name = detail.split("双方都讲", 1)[1].split("，", 1)[0]
        require(name in related or (name, "D") in labels, "共同主题无双边依据")
    else:
        require(q not in allowed or all(any(s["value"] == v for s in side.values())
                for side, v in zip(claims, q)), "回查材料需保留适用范围")
        require(related or labels or not (shared or allowed), "有同题候选，当前并列需复核")


def mentions(text, names):
    # Match the longest complete catalogue name. Spaces and hyphens may
    # introduce a variant, and a brand may itself contain the price delimiter.
    pattern = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    return {hit[0]: text[hit.end():] for hit in re.finditer("(?:" + pattern + ")(?=[ ，])", text)}


def audit_channel(section, panel, products, subject, inputs=None):
    series, total = panel["series"], panel["totals"]
    ids = set(panel["included"])
    if subject not in ids or panel["comparable"] < 2 or any(not Decimal(t["units"]) for t in total[4:]):
        require("缺可比基线" in section[0] and "暂缓" in section[4]
                and not re.search(r"\d+[%元台]", "".join(section)), "缺报跨渠道")
        return False
    rows = series[subject]
    by_name = {p["model"]: k for k, p in products.items() if k in ids}
    siblings, peers = (mentions(body, by_name) for body in section[:2])
    amounts = [sum(Decimal(r["units"]) for r in rows[j:j+2]) for j in (4, 6)]
    count = re.match(r"([\d.]+)→([\d.]+)台", section[0])
    require(count and [Decimal(n) for n in count.groups()] == amounts, "销量")
    require(pair(section[0], rate(rows, total, 4, 6), rate(rows, total, 6, 8)), "份额")

    # Strong counterexamples are required. Allow different defensible priority
    # orders and do not demand a particular action or a unique winning peer.
    strongest = []
    for name, key in by_name.items():
        if key == subject:
            continue
        data = series[key]
        before, after = rate(data, total, 4, 6), rate(data, total, 6, 8)
        if products[key]["role"] == "peer":
            strongest.append((after-before, name, before, after))
            if part := peers.get(name):
                require(pair(part, before, after), "外部对手份额")
            continue
        weekly = [rate(data, total, j, j+1) for j in range(4, 8)]
        if max(weekly[2:]) < min(weekly[:2]) or min(weekly[2:]) > max(weekly[:2]):
            require(pair(siblings.get(name, ""), before, after),
                    "缺同门反例")
    if strongest:
        delta, name, before, after = max(strongest)
        if delta > Decimal("0.01") and sum(abs(x[0]-delta) < Decimal("0.011") for x in strongest) == 1:
            require(pair(peers.get(name, ""), before, after), "遗漏外部增长")
    else:
        require("没有同口径" in section[1], "虚构竞品")

    def quotes(key):
        return {s["value"] for s in products[key]["sources"] if s["kind"] == "claim"}
    for line in section[2].splitlines():
        if "｜" not in line:
            require("缺可比对象" in line, "未知对照")
            continue
        name, detail = line.split("｜", 1)
        require(name in by_name and by_name[name] != subject, "越界比较")
        other = by_name[name]
        for comparison in detail.split("另看一项，"):
            audit_comparison(comparison, products[subject], products[other], inputs)
        left, right = price(rows[6:]), price(series[other][6:])
        if left is not None and right is not None and abs(left-right) > Decimal("0.005"):
            diff = re.match(r"后两周本款(贵|便宜)([\d.]+)元", detail)
            require(diff and (diff[1] == "贵") == (left > right)
                    and matches(diff[2], abs(left-right)), "价值比较价差")
    claims = re.findall("「([^」]+)」", section[3])
    require((claims and set(claims) <= quotes(subject)) or
            (not claims and ("缺可核" in section[3] or "暂不能用作主推依据" in section[3])), "卖点依据")
    require(pair(section[4], price(rows[4:6]), price(rows[6:])), "本品成交均价")
    match = re.search(r"本款减(.+?)为((?:[+-]?[\d.]+元|未知)→.+)", section[4])
    if match:
        require(match[1] in by_name and by_name[match[1]] != subject, "定价对象")
        ref = series[by_name[match[1]]]
        gaps = []
        for j in (4, 6):
            a, b = price(rows[j:j+2]), price(ref[j:j+2])
            gaps.append(None if a is None or b is None else a-b)
        require(pair(match[2], *gaps) and match[1] in section[2], "定价价差或取舍对象")
    else:
        require("缺可比价差" in section[4], "缺定价理由")
    return True


def check(data, result, pairs=None):
    ident, inputs = data["own"]["identity"], data["decision_inputs"]
    inputs = reference_inputs(inputs, pairs)
    require(result["sku"] == ident["sku"] and result["model"] == ident["model"]
            and result["version"] == data["version"], "身份或版本")
    sections = result["sections"]
    require([s["label"] for s in sections] == ["经营表现", "竞争威胁", "双方价值与取舍",
            "卖点要不要调", "价格要不要调", "判断边界"], "缺题")
    text = "\n\n".join([result["headline"], *(s["label"]+"　"+s["body"] for s in sections)])
    require(text == result["report"] and result["action"].strip() and
            all(w in result["headline"] for w in inputs["weeks"][-4:]), "展示或期间")
    require(not re.search("本款独有|已抢走|必然拉动|立即全面降价", text+result["action"]), "越界断言")
    products = {p["sku"]: p for p in inputs["products"]}
    panels = inputs["panels"]
    topics = {}
    for p in panels:
        channel = p["channel"]
        parts = []
        for s in sections[:5]:
            body = "\n"+s["body"]
            marker = "\n"+channel+"｜"
            require(body.count(marker) == 1, "渠道")
            content = body.split(marker)[1]
            for other in panels:
                content = content.split("\n"+other["channel"]+"｜")[0]
            parts.append(content)
        topics[channel] = audit_channel(parts, p, products, ident["sku"], inputs)
    return topics


def mutations(ans):
    # Rebuild the report so these reach the evidence tests, not just the
    # display-consistency guard. No mutation changes a frozen source receipt.
    for key, value in (("version", ""), ("action", "本款独有"), ("report", ""), ("sections", [])):
        yield {**ans, key: value}
    for index, pattern, replacement in (
        (0, r"\d+(?=→\d+台)", "9999999999"),
        (0, r"[\d.]+%", "999%"),
        (1, r"[\d.]+%", "999%"),
        (2, "「[^」]+」", "「未登记的宣传文字」"),
        (2, r"本款(?:贵|便宜)[\d.]+元", "本款贵9999999999元"),
        (3, "「[^」]+」", "「未登记的宣传文字」"),
        (4, r"为[+-]?[\d.]+元→", "为+9999999999元→"),
    ):
        bad = copy.deepcopy(ans)
        section = bad["sections"][index]
        body, changed = re.subn(pattern, replacement, section["body"], count=1)
        if not changed:
            continue
        section["body"] = body
        bad["report"] = "\n\n".join([bad["headline"], *(s["label"]+"　"+s["body"] for s in bad["sections"])])
        yield bad


def run(source, digest, results):
    raw = Path(source).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, "批次")
    items = [json.loads(line) for line in raw.splitlines()]
    answers = [json.loads(line) for line in Path(results).read_bytes().splitlines()]
    require(len(answers) == len({a["sku"] for a in answers}) == len(items) > 0, "重复或遗漏")
    total = good = blocked = 0
    for item, ans in zip(items, answers, strict=True):
        data = item["data"]
        scopes = check(data, ans, item.get("pairs"))
        total += len(scopes)
        good += sum(scopes.values())
        for bad in mutations(ans):
            try:
                check(data, bad, item.get("pairs"))
            except ValueError:
                blocked += 1
            else:
                raise ValueError("反例漏检")
    print(json.dumps(dict(products=len(items), channels=total, comparable=good, rejected=blocked)))


if __name__ == "__main__":
    run(*sys.argv[1:])
