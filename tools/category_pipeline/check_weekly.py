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


def audit_channel(section, panel, products, subject):
    series, total = panel["series"], panel["totals"]
    ids = set(panel["included"])
    if subject not in ids or panel["comparable"] < 2 or any(not Decimal(t["units"]) for t in total[4:]):
        require("缺可比基线" in section[0] and "暂缓" in section[4]
                and not re.search(r"\d+[%元台]", "".join(section)), "缺报跨渠道")
        return False
    rows = series[subject]
    by_name = {p["model"]: k for k, p in products.items() if k in ids}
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
            if name in section[1]:
                require(pair(section[1].split(name, 1)[1], before, after), "外部对手份额")
            continue
        weekly = [rate(data, total, j, j+1) for j in range(4, 8)]
        if max(weekly[2:]) < min(weekly[:2]) or min(weekly[2:]) > max(weekly[:2]):
            require(name in section[0] and pair(section[0].split(name, 1)[1], before, after),
                    "缺同门反例")
    if strongest:
        delta, name, before, after = max(strongest)
        if delta > Decimal("0.01") and sum(abs(x[0]-delta) < Decimal("0.011") for x in strongest) == 1:
            require(name in section[1] and pair(section[1].split(name, 1)[1], before, after), "遗漏外部增长")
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
        q = re.findall("「([^」]+)」", detail)
        require((not q and "优劣待核" in detail) or (len(q) == 2 and q[0] in quotes(subject)
                and q[1] in quotes(other)), "双方原文归属")
        theme = re.search("双方都讲([^，]+)，", detail)
        if theme:
            name = theme[1]
            require(len(q) == 2 and any(all(name[i:i+2] in item for item in q)
                    for i in range(len(name)-1)), "共同主题无双边依据")
        left, right = price(rows[6:]), price(series[other][6:])
        if left is not None and right is not None and abs(left-right) > Decimal("0.005"):
            diff = re.match(r"后两周本款(贵|便宜)([\d.]+)元", detail)
            require(diff and (diff[1] == "贵") == (left > right)
                    and matches(diff[2], abs(left-right)), "价值比较价差")
    claims = re.findall("「([^」]+)」", section[3])
    require((claims and set(claims) <= quotes(subject)) or
            (not claims and "缺可核" in section[3]), "卖点依据")
    require(pair(section[4], price(rows[4:6]), price(rows[6:])), "本品成交均价")
    match = re.search("本款减(.+?)为(.+)", section[4])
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


def check(data, result):
    ident, inputs = data["own"]["identity"], data["decision_inputs"]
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
        topics[channel] = audit_channel(parts, p, products, ident["sku"])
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
    items = [json.loads(line)["data"] for line in raw.splitlines()]
    answers = [json.loads(line) for line in Path(results).read_bytes().splitlines()]
    require(len({a["sku"] for a in answers}) == len(items) > 0, "重复或遗漏")
    total = good = blocked = 0
    for data, ans in zip(items, answers, strict=True):
        scopes = check(data, ans)
        total += len(scopes)
        good += sum(scopes.values())
        for bad in mutations(ans):
            try:
                check(data, bad)
            except ValueError:
                blocked += 1
            else:
                raise ValueError("反例漏检")
    print(json.dumps(dict(products=len(items), channels=total, comparable=good, rejected=blocked)))


if __name__ == "__main__":
    run(*sys.argv[1:])
