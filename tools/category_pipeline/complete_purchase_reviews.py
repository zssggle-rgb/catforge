"""Complete the read-only review for all peer directions, retaining exact prior requests."""
import argparse
from pathlib import Path

from review_purchase_pairs import prepare, findings, review, bounded, replay, pages
from intake import read, require
from run import digest, write_state


def complete(archive, previous, additional, size):
    _, known = prepare(archive)
    entries, queue = prepare(archive, full=True)
    new = {k: v for k, v in queue.items() if k not in known}
    votes = review(known, previous, size)
    votes.update(review(new, additional, size))
    return list(findings(entries, votes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha")
    parser.add_argument("cache", type=Path)
    parser.add_argument("model")
    parser.add_argument("out", type=Path)
    parser.add_argument("--size", type=int, default=24)
    parser.add_argument("--calls", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    require(args.sha and 1 <= args.size <= 32 and not args.out.exists(), "缺少来源、页长错误或覆盖输出")
    data = read(args.archive, args.sha)
    require(data["schema"] == "purchase-pair-audit-v3" and data["publishable"] is False, "不接受混版")
    _, known = prepare(data)
    _, queue = prepare(data, full=True)
    extra = sorted((k, v) for k, v in queue.items() if k not in known)
    count = sum(1 for _ in pages(extra, count=args.size))
    print("additional", len(extra), "batches", count, flush=True)
    ask = replay(args.calls, args.model) if args.offline else bounded(args.model, args.calls, 4 * count)
    rows = complete(data, replay(args.cache, args.model), ask, args.size)
    write_state(args.out, dict(schema="complete-purchase-review-v1", source=args.sha, rows=rows,
                                model=args.model, size=args.size, publishable=False))
    print(len(rows), digest(args.out))


if __name__ == "__main__":
    main()
