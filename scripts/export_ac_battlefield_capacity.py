"""Attach a reconciled month of allocated sales to reviewed AC battlefield profiles."""

import argparse
from collections import defaultdict
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def _percent(value, total):
    return f"{Decimal(value) * 100 / Decimal(total):.2f}%"


def _yuan(cents):
    return f"{Decimal(cents) / 100:,.2f}"


def _month_section(body, period, text):
    heading = f"## 市场空间 · {period}"
    section = heading + "\n\n" + text.strip() + "\n"
    start = list(re.finditer("^" + re.escape(heading) + "$", body, re.M))
    if len(start) > 1:
        raise ValueError(f"Duplicate monthly section: {period}")
    if not start:
        return body.rstrip() + "\n\n" + section
    tail = body[start[0].end() :]
    following = re.search(r"^## ", tail, re.M)
    return (
        body[: start[0].start()]
        + section
        + ("\n" + tail[following.start() :] if following else "")
    )


def build(allocation, original, read_page, allocation_hash):
    """Return complete pages, guarded before-hashes and local navigation."""
    meta = allocation["meta"]
    period = meta["period"]
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period):
        raise ValueError("Invalid month")
    if not (
        meta["project_id"] == original["project_id"] == "catforge-test"
        and meta["category_code"] == "AC"
        and meta["scope"] == "full"
        and meta["review_status"] == "model_estimate"
        and period == original["period"]
        and meta["membership_version"] == original["version"]
        and meta["graph_sha256"] == original["input_sha256"]
    ):
        raise ValueError("Allocation and reviewed graph do not match")
    skus = allocation["skus"]
    markets = allocation["markets"]
    summary = allocation["summary"]
    index = f"analysis/ac-battlefields-{period}"
    by_market = defaultdict(dict)
    for k, r in skus.items():
        if not re.fullmatch(r"AC\d+", k) or not r["markets"]:
            raise ValueError(f"Invalid SKU {k}")
        for b, a in r["markets"].items():
            if (
                b not in markets
                or not 0 <= a["share"] <= 1
                or min(a["units"], a["cents"]) < 0
                or int(a["units"]) != a["units"]
                or int(a["cents"]) != a["cents"]
            ):
                raise ValueError(f"Invalid allocated amount {k}/{b}")
            by_market[b][k] = a
        if abs(sum(a["share"] for a in r["markets"].values()) - 1) > 1e-8 or any(
            sum(a[t] for a in r["markets"].values()) != r[t] for t in ("units", "cents")
        ):
            raise ValueError(f"Unreconciled SKU {k}")
    qty = sum(r["units"] for r in skus.values())
    cash = sum(r["cents"] for r in skus.values())
    pairs = sum(len(v) for v in by_market.values())
    if (
        qty <= 0
        or cash <= 0
        or (len(skus), pairs, qty, cash)
        != (summary["skus"], summary["memberships"], summary["units"], summary["cents"])
        or (len(skus), pairs) != (meta["all_skus"], meta["all_memberships"])
        or set(by_market) != set(markets)
        or {
            f"analysis/ac-battlefield-{period}-{b.lower()}": sorted(v)
            for b, v in by_market.items()
        }
        != {slug: sorted(keys) for slug, keys in original["members"].items()}
    ):
        raise ValueError("Incomplete batch or unreviewed memberships")
    old, pages = {}, {}

    def base(slug):
        text = read_page(slug)
        if _sha(text.encode()) != original["pages"][slug]:
            raise ValueError(f"Original page changed: {slug}")
        old[slug] = original["pages"][slug]
        return text.rstrip()

    index_base = base(index)
    overview = []
    navigation = []
    for b, m in sorted(markets.items()):
        if not re.fullmatch(r"S\d{2}", b):
            raise ValueError(f"Invalid battlefield {b}")
        members = by_market[b]
        if (
            len(members),
            sum(a["units"] for a in members.values()),
            sum(a["cents"] for a in members.values()),
        ) != (m["sku"], m["units"], m["cents"]):
            raise ValueError(f"Unreconciled market {b}")
        slug = f"wiki/concepts/ac-battlefield-{b.lower()}"
        detail = f"analysis/ac-battlefield-capacity-{period}-{b.lower()}"
        member_page = f"analysis/ac-battlefield-{period}-{b.lower()}"
        share_q, share_c = _percent(m["units"], qty), _percent(m["cents"], cash)
        line = f"覆盖 {m['sku']} 款 SKU，估计销量 **{m['units']:,} 台**（样本销量份额 {share_q}），估计销额 **{_yuan(m['cents'])} 元**（样本销额份额 {share_c}）。"
        scope = f"{period} 月度样本 · {len(skus)} 款 · 专业电商与平台电商合计 · 跨战场基准分配 {meta['version']}。"
        pages[slug] = _month_section(
            base(slug),
            period,
            line + "\n\n" + scope + f" [[{detail}]] 逐款分配与口径。\n",
        )
        header = dict(
            type="analysis",
            title=f"{b} {m['name']} · {period} 市场空间",
            record_kind="battlefield_capacity",
            category_code="AC",
            project_id=meta["project_id"],
            period=period,
            battlefield_code=b,
            allocation_version=meta["version"],
            review_status="model_estimate",
            membership_version=meta["membership_version"],
            graph_sha256=meta["graph_sha256"],
            allocation_sha256=allocation_hash,
            sku_count=m["sku"],
            allocated_units=m["units"],
            allocated_revenue_cents=m["cents"],
            sample_skus=len(skus),
            sample_units=qty,
            sample_revenue_cents=cash,
        )
        lines = [
            "---",
            *(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in header.items()),
            "---",
            "",
            "# " + header["title"],
            "",
            line,
            "",
            scope,
            "",
            f"战场画像 [[{slug}]] · 本期成员与入围依据 [[{member_page}]] · 成交样本 [[sources/ac-batch-{period}]]。",
            "",
            "下表列出每款基准份额、整台对账与模型销额。不同战场可加总，成员 SKU 可重叠。小额分配按整台和分分别对账。",
            "",
            "|型号与当月事实|占本款成交|分配销量（台）|分配销额（元）|主次判断|",
            "|---|---:|---:|---:|---|",
        ]
        for k, a in sorted(members.items(), key=lambda row: (-row[1]["units"], row[0])):
            name = skus[k]["model"].replace("|", "／").replace("\n", " ")
            lines.append(
                f"|[[sources/ac-facts-{period}-{k.lower()}]] {name}|{a['share']:.2%}|{a['units']:,}|{_yuan(a['cents'])}|{skus[k]['status']}|"
            )
        pages[detail] = "\n".join(lines) + "\n"
        overview.append(
            f"|[[{slug}]] {m['name']}|{m['sku']}|{m['units']:,}|{share_q}|{_yuan(m['cents'])}|{share_c}|[[{detail}]]|"
        )
        navigation.append(
            f"|[{b} {m['name']}](pages/{slug}.md)|{m['sku']}|{m['units']:,}|{share_q}|{_yuan(m['cents'])}|{share_c}|[逐款分配](pages/{detail}.md)|"
        )
    caption = (
        f"全部 {len(skus)} 款、{pairs} 条成员归属，合计 {qty:,} 台、{_yuan(cash)} 元。"
    )
    cols = "|价值战场|覆盖 SKU|估计销量（台）|销量份额|估计销额（元）|销额份额|依据|\n|---|---:|---:|---:|---:|---:|---|"
    index_base = index_base.replace(
        "归属用于刻画竞争范围，销量与销额分配另行研究。",
        "归属用于刻画竞争范围，月度分配结果见本页市场空间。",
    )
    pages[index] = _month_section(
        index_base, period, caption + "\n\n" + cols + "\n" + "\n".join(overview) + "\n"
    )
    nav = (
        f"# 空调价值战场画像与市场空间 · {period}\n\n"
        + caption
        + " 专业电商与平台电商合计。\n\n"
        + cols
        + "\n"
        + "\n".join(navigation)
        + "\n"
    )
    return pages, old, nav


def export(allocation_path, original_dir, out):
    receipt = json.loads((original_dir / "manifest.json").read_bytes())
    raw = allocation_path.read_bytes()
    data = json.loads(gzip.decompress(raw))
    pages, old, nav = build(
        data,
        receipt,
        lambda slug: (original_dir / "pages" / (slug + ".md")).read_text(),
        _sha(raw),
    )
    manifest = dict(
        period=data["meta"]["period"],
        project_id=data["meta"]["project_id"],
        input_sha256=data["meta"]["graph_sha256"],
        allocation_sha256=_sha(raw),
        before=old,
        pages={s: _sha(t.encode()) for s, t in pages.items()},
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        for slug, text in pages.items():
            p = stage / "pages" / (slug + ".md")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        (stage / "manifest.json").write_text(_json(manifest) + "\n")
        (stage / "价值战场画像索引.md").write_text(nav)
        if not out.exists():
            stage.rename(out)
        elif any(
            not (out / p.relative_to(stage)).is_file()
            or (out / p.relative_to(stage)).read_bytes() != p.read_bytes()
            for p in stage.rglob("*")
            if p.is_file()
        ):
            raise ValueError("输出目录内有不同版本，请使用新目录")
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--allocation", type=Path, required=True)
    p.add_argument("--profiles", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    generated = export(args.allocation, args.profiles, args.out)
    print(f"{len(generated['pages'])} pages, {generated['period']}")
