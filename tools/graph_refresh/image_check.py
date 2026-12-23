"""Check every literal hit, including omissions, against the frozen regions. No builder calls."""
from __future__ import annotations

import re

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require

from .image_questions import contains
from .image_scan import LIMIT


def _match(page, line, query):
    row = page[line]
    terms = [t for t in query["terms"] if contains(row["text"], t)]
    if not terms or not query["headings"]:
        return terms, None
    x, y, _, bottom = row["box"]
    for item in [row, *sorted(page, key=lambda a: -a["box"][2])]:
        a, b, c, d = item["box"]
        if item is not row and (c > x or not 2*b < y + bottom < 2*d):
            continue
        if any(contains(item["text"], h) for h in query["headings"]):
            return terms, item
        if item is not row:
            break
    return [], None


def _pages(product, ocr, order):
    require(product["identity"] == "matched" or not product["pictures"], "Unverified source")
    remaining = {q["field"] for q in product["questions"]}
    for i, image in enumerate(sorted(product["pictures"], key=lambda x: order[str(x["id"])])):
        require((image["mpc_id"], image["model_code"], image["data_period"]) ==
                (product["row_id"], product["sku"], product["period"]), "Foreign image")
        file = ocr["files"][str(image["id"])]
        if not remaining or i >= LIMIT:
            require(file == {"status": "skipped", "sha256": None}, "Excess scan")
            continue
        require(file["status"] != "skipped", "Premature stop")
        sha = file["sha256"]
        require((sha is None and file["status"] != "read") or
                (file["status"] == "read" and re.fullmatch("[0-9a-f]{64}", sha or "")), "Bad receipt")
        if not sha:
            continue
        page = ocr["pages"][sha]
        w, h = page["size"]
        for region in page["regions"]:
            x, y, right, bottom = region["box"]
            require(0 <= x < right <= w and 0 <= y < bottom <= h and 0 <= region["confidence"] <= 1
                    and isinstance(region["text"], str), "Invalid OCR region")
        for q in product["questions"]:
            if any(_match(page["regions"], j, q)[0] for j in range(len(page["regions"]))):
                remaining.discard(q["field"])
        yield image["id"], sha, page


def verify(snapshot, ocr, report):
    require(snapshot["schema"] == "image-input/v1" and ocr["schema"] == "image-ocr/v1"
            and ocr["input"] == hash_of(snapshot) and ocr["engine"], "Unbound scan")
    photos = [str(i["id"]) for p in snapshot["products"] for i in p["pictures"]]
    require(len(photos) == len(ocr["files"]) and set(photos) == ocr["files"].keys()
            and {r["sha256"] for r in ocr["files"].values() if r["sha256"]} == ocr["pages"].keys(),
            "Wrong image coverage")
    require(report == dict(schema="image-audit/v1", input=ocr["input"], ocr=hash_of(ocr),
                           review_status="pending", products=report["products"])
            and len(report["products"]) == len(snapshot["products"]), "Unverified output")
    require(sorted(ocr["order"]) == sorted(photos), "Unbound scan order")
    order = {k: i for i, k in enumerate(ocr["order"])}
    count = 0
    for p, result in zip(snapshot["products"], report["products"]):
        pages = list(_pages(p, ocr, order))
        n = sum(ocr["files"][str(i["id"])]["status"] != "skipped" for i in p["pictures"])
        read = sum(bool(v["regions"]) for _, _, v in pages)
        require(result == dict(sku=p["sku"], source=p["source"], model=p["model"],
                               document=[p["period"], p["row_id"]], identity=p["identity"],
                               images=n, readable=read, failed=n - len(pages),
                               previews=sum(v["preview"] for _, _, v in pages), checks=result["checks"])
                and len(p["questions"]) == len(result["checks"]), "Changed product or question scope")
        for question, check in zip(p["questions"], result["checks"]):
            count += 1
            expected = set()
            for pk, sha, page in pages:
                for i, region in enumerate(page["regions"]):
                    terms, label = _match(page["regions"], i, question)
                    for term in terms:
                        expected.add(hash_of(dict(image_id=pk, line=i, sha256=sha, term=term,
                                                  region=region, heading=label)))
            status = "unavailable" if not read or len(pages) < n else "not_seen"
            require(check == dict(query=question, hits=check["hits"], status="found" if expected else status)
                    and len(expected) == len(check["hits"]) and expected == set(map(hash_of, check["hits"])),
                    "Missing, invented or misattributed quotation")
    scanned = sum(r["images"] for r in report["products"])
    return dict(verified=True, report=hash_of(report), ocr=report["ocr"], images=scanned, questions=count)
