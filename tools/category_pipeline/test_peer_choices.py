import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from peer_choice_package import approved, package
from peer_choices import calculate, candidates, external
from run import digest, write_state


class PeerChoicesTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "source").mkdir()
        members = {k: dict(sku=k, model=k, brand=k, own=k == "B", in_pool=k != "B",
                           market="m", attributes={"size": 1, "type": "x"}, row_id=k,
                           slots=[dict(slot=1, title=k, description=k)]) for k in "ABCDE"}
        self.data = dict(scope=dict(category_code="TEST", project_id="p", snapshot="s", period="W"),
                         products=members, policy=dict(brand_groups=[["A", "E"]], offer_scope=[]),
                         approval_scope=["A"], version="v", release="z", source={}, options=dict(model={}, workers=1),
                         market=dict(cuts={"m": []}, spec_fields=["type"], capacity_field="size",
                                     channels=["ch"], period="W", price_gap=.25, boundary_gap=.05),
                         weekly=[dict(id=k, data=dict(model_code=k, period_label="W", channel="ch",
                                     average_price_cny="100", quantity_units="1")) for k in members])

    def test_replay_signed_batch(self):
        def check(packets, *args):
            return {p["id"]: {b: dict(status="pass", reason="小户型", refs=["本/" + b, "候/" + b],
                    decision=dict(kind="直接", task="安装", required="空间", preference="齐平", gain="省电",
                                  tradeoff="更慢")) for b in p["checks"]} for p in packets}
        with patch("pool_job.review_packets", check):
            counts = calculate(self.data, self.root / "calc/TEST", review=True)
        self.assertEqual(counts, {"A": 3})
        src = self.root / "source/TEST.json"
        write_state(src, self.data)
        path = self.root / "baseline.json"
        write_state(path, {"TEST": dict(input=digest(src), targets=["A"], release="z", base_hash="prev")})
        report = package(self.root, digest(path), self.root / "review")
        approval = dict(decision="approved", reference="ref", relations_sha256=report["purchase_graph"]["sha256"],
                        report_sha256=digest(self.root / "review/pool-report.json"))
        result = approved(self.root, digest(path), self.root / "confirmed", approval)
        self.assertEqual(result["TEST"]["index"]["outgoing"], {"A": ["B", "C", "D"]})
        with self.assertRaises(ValueError):
            approved(self.root, digest(path), self.root / "bad", dict(approval, report_sha256="wrong"))
        write_state(src, dict(self.data, version="v2"))
        with self.assertRaises(ValueError):
            package(self.root, digest(path), self.root / "stale")

    def test_no_implicit_subjects(self):
        for rows in ([], ["B"], ["A", "A"]):
            with self.assertRaises(ValueError):
                candidates(dict(self.data, approval_scope=rows))
        a = self.data["products"]["A"]
        self.assertFalse(external(a, dict(a, sku="X"), []))
        self.assertFalse(external(a, dict(a, sku="Y", brand="Y", in_pool=False), []))
        a["slots"] *= 2
        with self.assertRaises(ValueError):
            candidates(self.data)

    def test_missing_week_does_not_imply_free(self):
        offers, retrieve, _ = candidates(dict(self.data, weekly=[]))
        self.assertTrue(all(not e["prices"] for e in offers["A"]))
        self.assertEqual(retrieve(["A"]), {"A": []})
        with self.assertRaises(ValueError):
            retrieve(["B"])
