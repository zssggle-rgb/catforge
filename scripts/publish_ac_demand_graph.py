"""Install, import and verify one reviewed snapshot on the CatForge test brain host."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile

from verify_ac_claim_family_graph import StdioBrain, verify


def checked_pages(graph, root, manifest, approval):
    digest = hashlib.sha256((graph / "manifest.json").read_bytes()).hexdigest()
    if (manifest.get("version") != "ac-demand-graph-v1" or manifest.get("review_status") != "approved_test_snapshot"
            or digest != approval["graph_manifest_sha256"]
            or any(manifest.get(k) != approval[k] for k in ("period", "scenes_manifest", "demand_manifest", "review_ref"))):
        raise ValueError("Graph differs from the approved snapshot")
    folder = graph / "pages"
    files = {p.relative_to(folder).with_suffix("").as_posix() for p in folder.rglob("*.md")}
    if not files or files != set(manifest["pages"]):
        raise ValueError("Staged page inventory differs")
    period = manifest["period"]
    allowed = re.compile(rf"(?:wiki/concepts/ac-demand-(?:task|scene|concern)-[a-z0-9-]+"
                         rf"|analysis/ac-demand-{re.escape(period)}(?:-(?:task|scene|concern)-[a-z0-9-]+)?"
                         rf"|analysis/ac-demand-profile-{re.escape(period)}-ac[0-9]+)")
    pages = {}
    refs = set()
    for slug in sorted(files):
        if not allowed.fullmatch(slug):
            raise ValueError(f"Unexpected owned slug: {slug}")
        data = (folder / (slug + ".md")).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["pages"][slug]:
            raise ValueError(f"Page hash differs: {slug}")
        target = root / (slug + ".md")
        if target.exists() and target.read_bytes() != data:
            raise ValueError(f"Conflicting canonical page: {slug}")
        pages[target] = data
        refs.update(re.findall(r"\[\[([^\]]+)\]\]", data.decode()))
    for slug in refs - files:
        if not re.fullmatch(r"sources/ac-[a-z0-9-]+", slug) or not (root / (slug + ".md")).is_file():
            raise ValueError(f"Missing external source: {slug}")
    return pages


def install(pages):
    for dest, content in pages.items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_file() and dest.read_bytes() == content:
            continue
        with NamedTemporaryFile(dir=dest.parent) as tmp:
            tmp.write(content)
            tmp.flush()
            try:
                os.link(tmp.name, dest)
            except FileExistsError:
                if dest.read_bytes() != content:
                    raise ValueError(f"Concurrent canonical change: {dest}")


def publish(graph, cli, root, approval, receipt):
    source_info = json.loads(subprocess.check_output([cli, "sources", "list", "--json"]))
    matches = [s for s in source_info["sources"] if s["id"] == "default"]
    if len(matches) != 1 or Path(matches[0]["local_path"]).resolve() != root.resolve():
        raise ValueError("Canonical root does not match the connected source")
    command = [cli, "serve", "--source-guard", "--surface", "full"]
    manifest = json.loads((graph / "manifest.json").read_text())
    with StdioBrain(command) as call:
        marker = call("get_page", slug="sources/ac-batch-" + approval["period"], body="none")
        meta = marker["frontmatter"]
        if (marker["source_id"], meta.get("project_id"), meta.get("category_code"), meta.get("record_kind")) != (
                "default", "catforge-test", "AC", "fact_batch"):
            raise ValueError("Expected the dedicated AC test brain")
    pages = checked_pages(graph, root, manifest, approval)
    install(pages)
    subprocess.run([cli, "import", str(graph / "pages"), "--allow-noncanonical-root", "--source", "default",
                    "--workers", "1", "--fresh", "--no-embed", "--json"], check=True)
    # Resolve references against the whole source, including earlier SKU and claim pages.
    # Replaying after an interruption must also revisit already imported analysis pages.
    installed_at = min(path.stat().st_mtime for path in pages if path.parent == root / "analysis")
    since = datetime.fromtimestamp(installed_at - 2, timezone.utc).isoformat()
    subprocess.run([cli, "extract", "links", "--source", "db", "--source-id", "default", "--type", "analysis",
                    "--since", since, "--workers", "1", "--json"], check=True)
    with StdioBrain(command) as call:
        result = verify(graph, call)
    result["graph_manifest_sha256"] = hashlib.sha256((graph / "manifest.json").read_bytes()).hexdigest()
    receipt.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("graph", "canonical-root", "approval", "receipt", "cli"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(publish(args.graph.resolve(), args.cli, args.canonical_root,
                             json.loads(args.approval.read_text()), args.receipt), ensure_ascii=False))
