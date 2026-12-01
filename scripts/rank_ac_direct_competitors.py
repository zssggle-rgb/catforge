"""Generate the factory's direct competitor candidates from a private snapshot bundle."""

import argparse
import json
from pathlib import Path
import tempfile

from ac_allocation.inputs import digest, read_json
from ac_direct.engine import Rules
from ac_direct.inputs import load_snapshot
from ac_direct.report import batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--entries", type=Path, help="全量购买理由文件，默认 inputs/entries.json"
    )
    parser.add_argument(
        "--rules", type=Path, default=Path(__file__).parent / "ac_direct" / "rules.json"
    )
    parser.add_argument("--sku", action="append", help="restrict targets only")
    args = parser.parse_args()
    rules = Rules.parse(read_json(args.rules))
    products, meta = load_snapshot(args.inputs, args.entries)
    targets = sorted(set(args.sku)) if args.sku else sorted(products)
    if set(targets) - products.keys():
        parser.error("unknown target SKU")
    meta["rules_sha256"] = digest(args.rules)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix=".direct-") as tmp:
        stage = Path(tmp) / "batch"
        summary = batch(products, meta, rules, stage, targets)
        if args.out.exists():
            if (
                not args.out.is_dir()
                or {p.name for p in stage.iterdir()}
                != {p.name for p in args.out.iterdir()}
                or any(digest(p) != digest(args.out / p.name) for p in stage.iterdir())
            ):
                parser.error("output differs; specify a new --out directory")
        else:
            stage.rename(args.out)
    print(
        json.dumps(
            {
                k: summary[k]
                for k in (
                    "targets",
                    "memberships",
                    "pair_rows",
                    "states",
                    "unique_core",
                )
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
