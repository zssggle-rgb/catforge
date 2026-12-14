"""Publish or independently verify a complete fact graph against a pinned team brain."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter

from review import canonical, hash_of, literal, load_config, snapshot_dir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "team_brain"))
from brain import Brain, Target, save_json
from team_mcp import check_page, connect_team


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def proof_batches(slugs, limit=48 * 1024):
    """Keep each psql argument small even for long, multi-byte external references."""
    batch, size = [], 0
    for slug in slugs:
        item = literal(slug)
        length = len(item.encode("utf-8")) + 1
        if length > limit:
            raise ValueError("Graph reference exceeds query limit")
        if size + length > limit:
            yield ",".join(batch)
            batch, size = [], 0
        batch.append(item)
        size += length
    if batch:
        yield ",".join(batch)


def format_graph_code(template, scope):
    code = template.format_map(scope).lower().replace("_", "-")
    if not re.fullmatch("[a-z0-9-]+", code):
        raise ValueError("Invalid graph code")
    return code


def slug_for(cfg, batch, node):
    publish = cfg["publish"]
    shared = node["kind"] in publish["shared_entity_kinds"]
    template = publish["shared_entity_slug_template" if shared else "slug_template"]
    slug = template.format(project_id=cfg["project_id"], graph_code=publish["graph_code"], batch_key=batch,
                           kind=node["kind"].replace("_", "-"), key_digest=hash_of(node["key"]))
    if not re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+", slug):
        raise ValueError("Invalid native page path")
    return slug


def page_for(cfg, batch, node):
    title = " ".join(node["title"].split())
    body = "# " + title + "\n\n" + canonical(node)
    page_type = cfg["publish"]["gbrain_page_type"]
    content = ("---\ntype: " + canonical(page_type) + "\ntitle: " + canonical(title)
               + "\ncatforge_node_id: " + canonical(node["id"]) + "\n---\n\n" + body)
    return {"slug": slug_for(cfg, batch, node), "content": content}, [page_type, title, node["id"], digest(body)]


def load_package(config, directory):
    cfg, model = load_config(config)
    files = cfg["outputs"]
    manifest = json.loads((directory / files["manifest"]).read_text())
    if (manifest["category"] != cfg["category"]["code"] or manifest["omitted_inputs"]
            or manifest["scope"] != cfg["publication_scope"]["name"]
            or manifest["config_sha256"] != hash_of([cfg, model])
            or set(manifest["input_rows"]) != set(cfg["inputs"])):
        raise ValueError("Expected a complete release matching this configuration")
    for kind, filename in files.items():
        if kind != "manifest" and hashlib.sha256((directory / filename).read_bytes()).hexdigest() != manifest["output_sha256"][kind]:
            raise ValueError("Output digest mismatch: " + kind)
    def rows(kind):
        with (directory / files[kind]).open() as data:
            return [json.loads(line) for line in data]
    return cfg, manifest, rows("nodes"), rows("edges")


class Projection:
    def __init__(self, cfg, manifest, nodes, edges, references=()):
        self.source = cfg["publish"]["source_id"]
        self.pages, self.proofs, self.links, self.by_id = {}, {}, {}, {}
        self.tag = cfg["publication_scope"]["native_link_source"] + "-" + manifest["batch_key"][:24]
        self.root = None
        self.required = set()
        for uid, slug, proof in references:
            if uid in self.by_id or slug in self.proofs:
                raise ValueError("Duplicate external graph identity")
            self.by_id[uid], self.proofs[slug] = slug, proof
            self.required.add(slug)
        for n in nodes:
            page, proof = page_for(cfg, manifest["batch_key"], n)
            slug = page["slug"]
            if n["id"] != n["kind"] + "-" + hash_of(n["key"]) or slug in self.proofs or n["id"] in self.by_id:
                raise ValueError("Invalid or duplicate native identity")
            self.pages[slug], self.proofs[slug], self.by_id[n["id"]] = page, proof, slug
            if n["kind"] == "batch":
                self.root = slug
        for e in edges:
            a, b = (self.by_id[e[k]] for k in ("from", "to"))
            rel = cfg["publication_scope"]["native_link_type"]
            if (a, b, rel) in self.links:
                raise ValueError("Two business edges collide in native graph")
            self.links[a, b, rel] = canonical(e)
        if (not self.root or Counter(n["kind"] for n in nodes) != manifest["nodes"]
                or Counter(e["kind"] for e in edges) != manifest["edges"]):
            raise ValueError("Graph totals differ from manifest")
        example = next((e for e in edges if e["kind"] == "sku_selling_point"), edges[0])
        self.example = [self.by_id[example[k]] for k in ("from", "to")]

    def missing(self, brain):
        source = literal(self.source)
        # Include unowned and soft-deleted pages: identical paths may not be adopted.
        pages = set(self.proofs)
        for batch in proof_batches(self.proofs):
            data = brain.sql("select json_build_array(slug,type,title,frontmatter->>'catforge_node_id',"
                             "encode(sha256(convert_to(btrim(compiled_truth,E'\\n\\r '),'UTF8')),'hex'),deleted_at) "
                             f"from pages where source_id={source} and slug in ({batch})")
            for line in data.splitlines():
                slug, *values, deleted = json.loads(line)
                if slug not in pages or deleted or values != self.proofs[slug]:
                    raise ValueError("Existing page differs: " + slug)
                pages.remove(slug)
        if pages & self.required:
            raise ValueError("Referenced fact page missing in target: " + min(pages & self.required))
        links = set(self.links)
        sql = ("select json_build_array(f.slug,t.slug,l.link_type,l.context) from links l "
               "join pages f on f.id=l.from_page_id join pages t on t.id=l.to_page_id "
               f"where f.source_id={source} and t.source_id={source} and l.link_source={literal(self.tag)}")
        for line in brain.sql(sql).splitlines():
            a, b, rel, context = json.loads(line)
            key = a, b, rel
            if key not in links or self.links[key] != context:
                raise ValueError("Existing native link or its source evidence differs")
            links.remove(key)
        return pages, links

    def write(self, brain, pages, links):
        with tempfile.TemporaryDirectory(dir=brain.home) as tmp:
            pp, ep = Path(tmp) / "pages", Path(tmp) / "links"
            with pp.open("w") as f:
                for slug in sorted(pages):
                    print(canonical(self.pages[slug]), file=f)
            with ep.open("w") as f:
                for a, b, rel in sorted(links):
                    print(canonical({"from_slug": a, "to_slug": b, "link_type": rel, "link_source": self.tag,
                                     "from_source_id": self.source, "to_source_id": self.source,
                                     "context": self.links[a, b, rel]}), file=f)
            binary = Path(brain.t.gbrain_bin)
            with (brain.home / "catforge-native-import.log").open("w") as log:
                subprocess.run([binary.parent / "bun", Path(__file__).with_name("native-import.ts"), binary,
                                brain.t.expected_brain_id, self.source, pp, ep], cwd=brain.home,
                               env=brain.native_env(), stdout=log, stderr=log, check=True)

    def check_client(self, client):
        for slug in [self.root, *self.example]:
            check_page(client.call("get_page", slug=slug, source_id=self.source),
                       {"slug": slug, "source": self.source, "body_sha256": self.proofs[slug][-1]})
        a, b = self.example
        for method, slug, other in (("get_links", a, b), ("get_backlinks", b, a)):
            cursor = None
            while True:
                args = {"slug": slug, "source_id": self.source, "limit": 100}
                if cursor:
                    args["cursor"] = cursor
                rows = client.call(method, **args)
                if any(other in r.values() for r in rows):
                    break
                cursor = rows[-1].get("next_cursor") if rows else None
                if not cursor:
                    raise ValueError("Team client cannot follow " + method)


def execute(action, config, package, target_path):
    if not package:
        package = snapshot_dir(load_config(config)[0]) / "graph"
    cfg, manifest, nodes, edges = load_package(config, package)
    projection = Projection(cfg, manifest, nodes, edges)
    return deliver(action, cfg, manifest, projection, target_path)


def deliver(action, cfg, manifest, projection, target_path, on_verified=None, *, timings=None, before_verify=None):
    """Publish an immutable package; optional release activation runs under the same target lock."""
    target = Target.load(target_path or os.environ[cfg["publish"]["target_config_env"]])
    if (target.name != cfg["publish"]["expected_target_name"] or target.source != projection.source
            or not target.expected_brain_id):
        raise ValueError("Target name, source or pinned brain identity missing or mismatched")
    brain = Brain(target)
    if brain.preflight()["action"] != "reuse":
        raise ValueError("Selected brain is not ready")
    journal = brain.home / "catforge-fact-releases"
    journal.mkdir(mode=0o700, exist_ok=True)
    with (journal / "publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        client = connect_team(brain.endpoint, brain.handoff, target.expected_brain_id, target.source)
        if before_verify:
            before_verify(brain, client)
        state = journal / (hash_of(projection.root) + ".json")
        fingerprint = hash_of(manifest)
        if state.exists() and json.loads(state.read_text())["manifest_sha256"] != fingerprint:
            raise ValueError("Batch already reserved with different inputs or configuration")
        pages, links = projection.missing(brain)
        if action == "publish":
            save_json(state, {"manifest_sha256": fingerprint, "status": "verifying"})
            if timings is not None:
                timings["native_write"] = 0.0
            if pages or links:
                write_started = perf_counter()
                projection.write(brain, pages, links)
                if timings is not None:
                    timings["native_write"] = perf_counter() - write_started
                if any(projection.missing(brain)):
                    raise ValueError("Incomplete native readback after import")
        elif pages or links:
            raise ValueError(f"Missing native pages or links ({len(pages)}, {len(links)})")
        projection.check_client(client)
        receipt = {"status": "verified", "manifest_sha256": fingerprint, "brain_id": target.expected_brain_id,
                   "source": target.source, "graph": cfg["publish"]["graph_name"], "entry": projection.root,
                   "pages_verified": len(projection.pages), "links_verified": len(projection.links), "sample_bidirectional": True,
                   "pages_missing_before": len(pages), "links_missing_before": len(links)}
        if on_verified:
            receipt.update(on_verified(brain, client, projection))
        if action == "publish":
            save_json(state, receipt)
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("publish", "verify"))
    for name in ("config", "package", "target"):
        parser.add_argument("--" + name, type=Path, required=name == "config")
    args = parser.parse_args()
    print(canonical(execute(args.action, args.config, args.package, args.target)))
