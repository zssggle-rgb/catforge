"""Compare the staged graph to a dedicated GBrain through read-only MCP operations."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path


class StdioBrain:
    def __init__(self, argv):
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, encoding="utf-8")
        self.seq = 0

    def _send(self, msg):
        self.process.stdin.write(json.dumps(msg) + "\n")
        self.process.stdin.flush()

    def _rpc(self, method, params):
        self.seq += 1
        self._send(dict(jsonrpc="2.0", method=method, params=params, id=self.seq))
        for line in self.process.stdout:
            msg = json.loads(line)
            if msg.get("id") == self.seq:
                if "error" in msg:
                    raise RuntimeError(f"RPC failed for {method}: {msg['error'].get('code')}")
                return msg["result"]
        raise RuntimeError("Test brain MCP connection closed")

    def __enter__(self):
        try:
            self._rpc("initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                          clientInfo=dict(name="catforge-claim-readback", version="1")))
            self._send(dict(jsonrpc="2.0", method="notifications/initialized"))
            return self.call
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        self.process.stdin.close()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait(timeout=10)

    def call(self, name, **kwargs):
        response = self._rpc("tools/call", dict(name=name, arguments=dict(source_id="default", **kwargs)))
        data = json.loads(response["content"][0]["text"])
        if response.get("isError") or isinstance(data, dict) and "error" in data:
            raise RuntimeError(f"{name} failed on {kwargs.get('slug')}: {data.get('code', 'tool_error')}")
        return data


def _links(call, op, slug, field):
    opts = {}
    result = set()
    while True:
        rows = call(op, slug=slug, limit=5000, **opts)
        result.update(row[field] for row in rows if row["from_source_id"] == row["to_source_id"] == "default")
        if not rows or not rows[-1].get("next_cursor"):
            return result
        opts["cursor"] = rows[-1]["next_cursor"]


def _check_body(call, slug, local):
    page = call("get_page", slug=slug, view="markdown", body="window", bytes={"offset": 0, "length": 180000})
    first = page
    fragments = [page["window"]["text"]]
    while page.get("next_cursor"):
        following = call("get_page", slug=slug, cursor=page["next_cursor"], view="markdown", body="window")
        if following["revision"] != first["revision"] or following["window"]["byte_start"] != page["window"]["byte_end"]:
            raise ValueError(f"Inconsistent page window: {slug}")
        fragments.append(following["window"]["text"])
        page = following
    _, header, body = local.split("---\n", 2)
    for line in header.splitlines():
        key, raw = line.split(": ", 1)
        actual = first[key] if key in ("type", "title") else first["frontmatter"].get(key)
        if actual != json.loads(raw):
            raise ValueError(f"Page metadata differs: {slug}/{key}")
    if "".join(fragments).split("---\n", 2)[2].strip() != body.strip():
        raise ValueError(f"Stored evidence text differs: {slug}")
    return set(re.findall(r"\[\[([^\]]+)\]\]", body))


def verify(folder, call):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    batch = call("get_page", slug="sources/ac-batch-" + manifest["period"], body="none")
    if batch.get("source_id") != "default" or batch["frontmatter"].get("project_id") != "catforge-test":
        raise ValueError("Wrong target brain or source")
    owned = set(manifest["pages"])
    inverse = defaultdict(set)
    for slug, digest in manifest["pages"].items():
        data = (folder / "pages" / (slug + ".md")).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Staged page differs from manifest: {slug}")
        expected = _check_body(call, slug, data.decode())
        actual = _links(call, "get_links", slug, "to_slug")
        if expected != actual:
            raise ValueError(f"Forward edges differ: {slug}, missing {sorted(expected-actual)[:3]}, extra {sorted(actual-expected)[:3]}")
        for target in expected:
            inverse[target].add(slug)
    for i, (target, expected) in enumerate(sorted(inverse.items()), 1):
        actual = _links(call, "get_backlinks", target, "from_slug") & owned
        if expected != actual:
            raise ValueError(f"Reverse edges differ: {target}, missing {sorted(expected-actual)[:3]}, extra {sorted(actual-expected)[:3]}")
        if i % 1000 == 0:
            print(f"Verified {i} reverse targets", file=sys.stderr, flush=True)
    return {**{k: v for k, v in manifest.items() if k != "pages"}, "verified_pages": len(owned),
            "verified_links_each_direction": sum(map(len, inverse.values())), "reverse_targets": len(inverse),
            "forward_differences": 0, "reverse_differences": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not cmd:
        parser.error("Supply the target test brain stdio MCP command after --")
    with StdioBrain(cmd) as call:
        receipt = verify(args.graph, call)
    args.receipt.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    main()
