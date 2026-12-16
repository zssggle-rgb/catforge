"""Generate SQL or build, verify and trace a review package on authorized local inputs."""
import argparse
import json
from pathlib import Path

from tools.fact_graph.review import canonical
from .availability import inventory_sql
from .bindings import read_receipt
from .daily import daily_sql
from .evidence import Evidence
from .package import compile_files, lineage, verify, write_package
from .sources import configuration, export_sql, read_extract, year_to_date


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    period = actions.add_parser("sql").add_mutually_exclusive_group(required=True)
    period.add_argument("--weeks", nargs="+")
    period.add_argument("--year-through", help="All business weeks from week 1 to YYWww inclusive")
    actions.add_parser("inventory-sql").add_argument("--through", required=True)
    actions.add_parser("daily-sql").add_argument("--days", nargs="+", required=True)
    freeze = actions.add_parser("evidence")
    for name in ("daily", "operators", "domain", "voc", "checker-policy", "inventory"):
        freeze.add_argument("--"+name, type=Path)
    freeze.add_argument("--voc-project")
    for name in ("build", "verify", "trace"):
        cmd = actions.add_parser(name)
        cmd.add_argument("--input", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--receipt", type=Path)
        cmd.add_argument("--evidence", type=Path)
        cmd.add_argument("--receipt-sha256")
        if name == "trace":
            cmd.add_argument("--start", required=True)
            cmd.add_argument("--reverse", action="store_true")
            cmd.add_argument("--sku")
    args = parser.parse_args(argv)
    cfg = configuration(args.category)
    if args.action == "inventory-sql":
        print(inventory_sql(cfg, args.through))
        return
    if args.action == "daily-sql":
        print(daily_sql(cfg, args.days))
        return
    if args.action == "evidence":
        def lines(path):
            return [json.loads(r) for r in path.read_bytes().splitlines()] if path else []
        data = Evidence.select(cfg, lines(args.daily), lines(args.operators),
                               json.loads(args.domain.read_bytes()) if args.domain else None,
                               lines(args.voc), args.voc_project,
                               json.loads(args.checker_policy.read_bytes()) if args.checker_policy else None,
                               lines(args.inventory) if args.inventory else None)
        print(canonical(data.payload()))
        return
    if args.action == "sql":
        print(export_sql(cfg, args.weeks or year_to_date(args.year_through)), end="")
        return
    frozen = read_extract(args.input, cfg)
    capture = read_receipt(args.receipt, args.receipt_sha256)
    evidence = Evidence.read(args.evidence)
    if args.action == "build":
        write_package(args.out, compile_files(cfg, frozen, capture, evidence))
    result = verify(args.out, cfg, frozen, capture, evidence)
    print(canonical(lineage(result, args.start, args.reverse, args.sku) if args.action == "trace" else result[0]))


if __name__ == "__main__":
    main()
