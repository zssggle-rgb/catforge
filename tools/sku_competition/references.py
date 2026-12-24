"""Adapt optional benchmark and verbatim workbooks to exact SKU-pair references."""

import argparse
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from tools.sku_competition.competition import export_csv, read_csv


def norm(value):
    return unicodedata.normalize("NFKC", str(value or "")).upper().strip().replace(" ", "")


def collect(roster, brand, business, sheet, voc):
    from openpyxl import load_workbook
    rows = read_csv(roster)
    ids = {r["SKU"] for r in rows}
    home = {r["SKU"] for r in rows if r["品牌"] == brand}
    models, named = defaultdict(set), defaultdict(set)
    for r in rows:
        models[norm(r["型号"])].add(r["SKU"])
        named[norm(r["品牌"] + r["型号"])].add(r["SKU"])
    records = set()
    book = load_workbook(business, read_only=True, data_only=True)
    try:
        for n, line in enumerate(book[sheet].values, 1):
            anchor = named.get(norm(line[1]), set())
            if len(anchor) != 1 or not anchor <= home:
                continue
            for label in line[2:5]:
                peer = named.get(norm(label), set())
                if len(peer) == 1 and peer != anchor:
                    records.add((next(iter(anchor)), next(iter(peer)), "业务对照", f"{business.name}/{sheet}/{n}"))
    finally:
        book.close()
    tokens = sorted(models, key=lambda x: (-len(x), x))
    pattern = re.compile(r"(?<![A-Z0-9/+\-])(?:" + "|".join(map(re.escape, tokens)) + r")(?![A-Z0-9/+\-])")
    book = load_workbook(voc, read_only=True, data_only=True)
    try:
        iterator = iter(book["原声索引"].values)
        head = next(iterator)
        for line in iterator:
            r = dict(zip(head, line))
            body = norm(r["评论或帖子原文"])
            mentions = set()
            for name in pattern.findall(body):
                if len(models[name]) == 1:
                    mentions.update(models[name])
            if not mentions:
                continue
            if r["SKU编码"] in ids:
                mentions.add(r["SKU编码"])
            for a in home & mentions:
                for b in mentions - {a}:
                    records.add((a, b, "原声型号共现", f"{voc.name}/原声索引/{r['CSV原行']}"))
    finally:
        book.close()
    header = ["anchor", "peer", "kind", "evidence_id"]
    return [dict(zip(header, r)) for r in sorted(records)]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for field in ("roster", "business", "voc", "out"):
        p.add_argument("--" + field, type=Path, required=True)
    p.add_argument("--brand", required=True)
    p.add_argument("--sheet", required=True)
    args = p.parse_args()
    export_csv(args.out, collect(args.roster, args.brand, args.business, args.sheet, args.voc),
               ["anchor", "peer", "kind", "evidence_id"])
