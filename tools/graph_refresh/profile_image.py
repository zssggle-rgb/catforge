"""Look up predeclared text on original images. No semantic model or graph writer."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import TypedDict

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.sources import require

from .image_questions import matches
from .image_scan import engine_id, scan
from .image_source import freeze
from .sources import read


class Hit(TypedDict):
    image_id: int
    sha256: str
    line: int
    term: str
    region: dict
    heading: dict | None


def hits(question, pictures, ocr):
    for picture in pictures:
        image_id = picture["id"]
        sha = ocr["files"][str(image_id)]["sha256"]
        if sha:
            regions = ocr["pages"][sha]["regions"]
            for i, term, label in matches(question, regions):
                yield Hit(image_id=image_id, sha256=sha, line=i, term=term, region=regions[i], heading=label)


def build(snapshot, ocr):
    require(ocr["input"] == hash_of(snapshot), "Different image input")
    results = []
    for p in snapshot["products"]:
        files = [f for i in p["pictures"] if (f := ocr["files"][str(i["id"])])["status"] != "skipped"]
        pages = [ocr["pages"][f["sha256"]] for f in files if f["sha256"]]
        readable = sum(bool(page["regions"]) for page in pages)
        checks = []
        for q in p["questions"]:
            evidence = list(hits(q, p["pictures"], ocr))
            state = "found" if evidence else ("not_seen" if readable and len(pages) == len(files) else "unavailable")
            checks.append(dict(query=q, status=state, hits=evidence))
        results.append(dict(sku=p["sku"], model=p["model"], source=p["source"],
                            document=[p["period"], p["row_id"]], identity=p["identity"],
                            images=len(files), readable=readable, failed=len(files) - len(pages),
                            previews=sum(pg["preview"] for pg in pages), checks=checks))
    return dict(schema="image-audit/v1", input=hash_of(snapshot), ocr=hash_of(ocr),
                review_status="pending", products=results)


def main():
    from .image_check import verify

    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    src = actions.add_parser("freeze")
    for field in ("site", "batch", "plan", "rules"):
        src.add_argument(field, type=Path)
    src.add_argument("--image-reader")
    src.add_argument("--only-image", action="append", type=int, default=[])
    src.add_argument("--audit", nargs=3, action="append", default=[], metavar=("CATEGORY", "SKU", "FIELD"))
    for name in ("scan", "build", "check"):
        cmd = actions.add_parser(name)
        cmd.add_argument("snapshot", type=Path)
        if name == "scan":
            cmd.add_argument("--host", action="append", required=True)
            cmd.add_argument("--reuse", nargs=3, metavar=("INPUT", "OCR", "DIGEST"))
        else:
            cmd.add_argument("ocr", type=Path)
        if name == "check":
            cmd.add_argument("candidate", type=Path)

    args = parser.parse_args()
    if args.action == "freeze":
        result = freeze(args.site, args.batch, read(args.plan), read(args.rules), args.audit, args.image_reader,
                        args.only_image)
    elif args.action == "scan":
        prior = prior_input = None
        if args.reuse:
            prior_input, prior = read(args.reuse[0]), read(args.reuse[1])
            require(hash_of(prior) == args.reuse[2], "Changed OCR cache")
        result = scan(read(args.snapshot), args.host, engine_id(), previous=prior, previous_input=prior_input)
    else:
        snapshot, ocr = read(args.snapshot), read(args.ocr)
        report = read(args.candidate) if args.action == "check" else build(snapshot, ocr)
        receipt = verify(snapshot, ocr, report)
        result = receipt if args.action == "check" else report
    print(canonical(result))


if __name__ == "__main__":
    main()
