import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from .checker_policy import CheckerPolicy, RULE, shop_key
from .daily import Listing
from .evidence import Evidence
from .package import compile_files, verify, write_package
from .sources import configuration, read_extract
from .test_evidence import listing
from .test_sources import example, save_input


def rules(**kwargs):
    policy = dict(version="v1", evidence_id="test", approved_on="2026-12-15", official_names=["例店"],
                  own_names=["本品店"], review_brands=["待查品牌"])
    return dict(policy, **kwargs)


def competitor(i, name, **changes):
    return listing(id=i, source="checker", model_code="X", model="example-X", shop=name, shop_id=None, **changes)


class CheckerTests(unittest.TestCase):
    def test_precedence_and_trace(self):
        cfg = configuration("REFRIGERATOR")
        rows = [competitor(1, " 例店 "), competitor(2, "例店二"), competitor(3, "例店京东自营旗舰店"),
                competitor(4, "本品店"), competitor(5, "例店", platform="非京东"), competitor(6, None),
                listing(id=7, source="checker", shop="例店"), listing(id=8, source="checker", shop="自营店"),
                listing(id=9, shop="本品京东自营旗舰店")]
        ev = Evidence.select(cfg, rows, [], None, [], None, rules())
        with tempfile.TemporaryDirectory() as tmp:
            source, dest = Path(tmp)/"base", Path(tmp)/"graph"
            save_input(source, example(cfg))
            data = read_extract(source, cfg)
            files = compile_files(cfg, data, evidence=ev)
            write_package(dest, files)
            _, nodes, edges, _ = verify(dest, cfg, data, evidence=ev)
            before = replace(ev, checker_policy=None)
            self.assertNotIn("checker_policy", before.payload())
            self.assertNotEqual(files["manifest.json"], compile_files(cfg, data, evidence=before)["manifest.json"])
            with self.assertRaises(ValueError):
                verify(dest, cfg, data, evidence=replace(ev, checker_policy=rules(official_names=["例店二"])))
        report = json.loads(files["evidence.json"])
        self.assertEqual([x["reason"] for x in report["gaps"]], ["own_shop", "own_sku", "own_sku"])
        listings = {n["data"]["hits"][0]["id"]: n for n in nodes if n["kind"] == "listing"}
        self.assertEqual({i: n["data"]["role"] for i,n in listings.items()},
                         {1:"official", 2:"channel", 3:"channel", 5:"channel", 6:"unknown", 9:"channel"})
        self.assertEqual(listings[3]["data"]["price_basis"], "jd_self_operated")
        self.assertNotIn("price_basis", listings[9]["data"])
        links = {(e["from"], e["kind"], e["to"]) for e in edges}
        self.assertIn(("source:checker", "classified_by", RULE), links)
        self.assertIn((RULE, "allows_shop", shop_key("例店")), links)
        self.assertIn((listings[1]["id"], "matched_shop", shop_key("例店")), links)

    def test_policy_boundary(self):
        for names in ([], ["-"], ["重复", "重复"], [" 京东店"], ["本品店"], ["京东自营旗舰店"]):
            with self.assertRaises(ValueError):
                CheckerPolicy(**rules(official_names=names))
        policy = CheckerPolicy(**rules())
        row = Listing(**competitor(1, "例店"))
        item = dict(own=False, in_pool=True, brand_name="待查品牌")
        self.assertEqual(policy.exclude(row, item), "brand_review")
        self.assertEqual(policy.exclude(row, dict(item, in_pool=False)), "outside_pool")
        self.assertEqual(policy.exclude(row, dict(item, own=True)), "own_sku")
        self.assertEqual(policy.classify(replace(row, platform=None))[0], "unknown")
