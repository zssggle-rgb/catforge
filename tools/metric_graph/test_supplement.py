import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from .graph import Graph, Scope
from .supplement import attach_supplement, basis_with_exceptions, extend, load_batch


class SupplementTest(unittest.TestCase):
    def setUp(self):
        self.cfg = SimpleNamespace(category="TV", project="catforge")
        self.basis = dict(cuts={"M": [1000]}, labels={"M": ["low", "high"]})
        self.ev = SimpleNamespace(domain=dict(segmentation=self.basis, groups=[], members=[], skus={}),
                                  pool=dict(summary={}, profiles={"N": dict(attribute_digest="x", period="p",
                                            row_id=1, attributes=dict(size="12"))}))
        self.roster = {"N": dict(model_name="M1", brand_name="Brand", own=False, in_pool=True, status="matched")}
        self.row = dict(sku="N", project_id="catforge", category_code="TV", status="已校验", groups=1, own=False,
                        model="M1", brand="Brand", market="M", evidence_id="src", profile_sha256="f", review="多主张")
        scope = dict(category_code="TV", project_id="catforge")
        def node(key, **fields):
            return dict(**scope, kind=key.split(":")[0], id=key, data=dict(sku="N", **fields))
        self.data = {"profiles.jsonl": [self.row], "bands.json": [self.basis],
                     "memberships.jsonl": [dict(sku="N", ref="market:m", name="M", evidence_id="src")],
                     "supplement-nodes.jsonl": [
                         node("profile:N", attribute_digest="x", raw_row_id=1, period="p", profile_sha256="f"),
                         node("sku_product_group:g", detail={"角色": "本款价值主张"}),
                         node("profile_item:N:S1", detail={"prominence": "主"}),
                         node("parameter:N:P.size", field="size", raw="12")],
                     "supplement-edges.jsonl": [
                         dict(scope, **{"from": "sku_product_group:g", "kind": "产品分组卖点",
                                       "to": "profile_item:N:S1", "data": {}})]}

    def test_extension(self):
        ev = extend(self.cfg, self.roster, self.ev, self.data, "d")
        self.assertEqual(self.ev.domain["groups"], [])
        self.assertNotIn("角色", ev.domain["groups"][0]["detail"])
        graph = Graph(Scope("catforge", "TV", "1", "v"))
        for k in ("sku:N", "profile:N", "product_group:g", "market:m"):
            graph.node(k, name="M")
        graph.link("sku:N", "member_of", "market:m")
        attach_supplement(graph, ev.pool)
        self.assertNotIn("prominence", graph.nodes["profile_item:N:S1"]["data"]["detail"])
        self.assertIn(("product_group:g", "产品分组卖点", "profile_item:N:S1"), graph.edges)
        self.assertTrue(graph.nodes["profile:N"]["data"]["catalog"]["priority_review"])
        ev.pool["supplement"]["links"].clear()
        self.assertRaises(ValueError, attach_supplement, graph, ev.pool)

    def test_closed_boundary(self):
        for k, val in (("brand", "other"), ("category_code", "AC"), ("groups", 0), ("own", True)):
            data = dict(self.data, **{"profiles.jsonl": [dict(self.row, **{k: val})]})
            self.assertRaises(ValueError, extend, self.cfg, self.roster, self.ev, data, "d")
        self.data["supplement-edges.jsonl"][0]["kind"] = "compares_to"
        self.assertRaises(ValueError, extend, self.cfg, self.roster, self.ev, self.data, "d")

    def test_market_boundaries(self):
        proposed = dict(cuts={"M": [1000], "new": []}, labels={"M": ["low", "high"], "new": ["按实价比较"]})
        self.assertEqual(basis_with_exceptions(self.basis, proposed, ["new"]), proposed)
        self.assertRaises(ValueError, basis_with_exceptions, self.basis, proposed, ["M"])
        proposed["cuts"]["M"] = [500]
        self.assertRaises(ValueError, basis_with_exceptions, self.basis, proposed, ["new"])

    def test_receipt_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "TV").mkdir()
            def save(name, rows):
                file = root / name
                file.write_bytes(b"".join((json.dumps(r) + "\n").encode() for r in rows))
                return hashlib.sha256(file.read_bytes()).hexdigest()
            summary = {}
            for name, keys in [("profile", ["profiles.jsonl", "supplement-nodes.jsonl", "supplement-edges.jsonl"]),
                               ("market", ["bands.json", "memberships.jsonl"])]:
                files = {k: save("TV/" + k, self.data[k]) for k in keys}
                file = name + "-audit.jsonl"
                summary[file] = save(file, [dict(category_code="TV", project_id="catforge", files=files,
                                                  review_status="candidate")])
            stamp = save("verified-candidate.json", [dict(category_codes=["TV"], project_id="catforge", summary=summary)])
            self.assertEqual(load_batch(root, stamp, self.cfg), self.data)
            save("TV/profiles.jsonl", [])
            self.assertRaises(ValueError, load_batch, root, stamp, self.cfg)
