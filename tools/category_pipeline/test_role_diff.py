"""No live models or category-specific expectations."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import role_core
import role_diff as build
import role_diff_check as audit
import role_diff_order as job
import role_facts
from test_role_facts import fixture, register


def sample():
    raw = fixture()
    raw["topics"]["q"]["signals"] = [["P", "有"], ["Q", "低"]]
    keys = sorted(raw["docs"])
    facts = role_facts.generate(raw, keys)
    for product in facts["products"].values():
        for comparison in product["comparisons"].values():
            comparison["relation"].update(segment=True, same_brand=False)
    ranks = dict(a=["b"], b=["a"], c=[], z=[])
    masks = {k: deepcopy(ranks) for k in facts["topics"]}
    data = dict(facts=facts, pins={}, original=ranks, grouping={"Q"}, scope={}, nodes=raw["nodes"],
                masks=masks, model="fake")
    for s, node in facts["index"].items():
        node["parameters"]["P"].update(evidence_id=s, raw="有" if s == "a" else "无")
        node["passages"]["r"]["text"] = ("电动控制输出速率12kg/4h" if s == "a" else "手动调节输出速率7kg/4h")
        node["reasons"]["h"]["refs"] = ["r"]
        for ref in node["passages"].values():
            ref.setdefault("evidence_id", s)
    data["core"] = role_core.generate(data, keys, masks)
    return data


class TestDifference(TestCase):
    def setUp(self):
        self.data = sample()
        self.keys = list("abcz")
        self.votes = [["a", "b", "h", ["电动控制", "手动调节"], "r", "r"]]

    def checked(self):
        g = build.generate(self.data, self.keys, self.votes)
        self.assertEqual(g, build.generate(self.data, self.keys[::-1], self.votes))
        audit.verify(g, self.data, self.keys, self.votes)
        return g["products"]["a"]["peers"]["b"]

    def test_rate_and_reverse_evidence(self):
        row = self.checked()
        self.assertEqual("reported_rate", row["reasons"]["h"]["decision"])
        self.assertEqual("无", row["registration"]["P"]["right"]["value"])
        self.assertEqual(["q"], row["registration"]["P"]["parallel"])
        self.assertEqual(["r", "12"], row["reasons"]["h"]["rates"][0]["left"])
        for value in ("手动调节输出速率7kg/8h", "手动调节输出速率7kg", "其他产品7kg/4h", "输出速率≤7kg/4h", "输出速率12kg/4h另"):
            self.data["facts"]["index"]["b"]["passages"]["r"]["text"] = value
            self.assertFalse(build.generate(self.data, self.keys, [])["products"]["a"]["peers"]["b"]
                             ["reasons"]["h"]["rates"])

    def test_missing_conflicts_and_retrieval(self):
        node = self.data["facts"]["index"]["b"]
        for v in (None, "", "-", "未知"):
            node["parameters"]["P"]["raw"] = v
            self.assertFalse(self.checked()["registration"])
        node["parameters"]["P"]["raw"] = "无"
        node["conflicts"] = [dict(field="P")]
        self.assertFalse(self.checked()["registration"])
        self.assertEqual([], audit.screen(self.data, [["a", "b", "h", "路", "r", "ghost"]]))
        self.assertFalse(audit.screen(self.data, [["a", "b", "h", ["输出速率", "输出速率"], "r", "r"]]))
        node["passages"]["r"]["text"] = "手动调节输出速率7kg"
        row = self.data["facts"]["products"]["a"]["comparisons"]["b"]["reasons"]["h"]
        row.update(state="收窄", refs=["r"])
        self.assertEqual("route_candidate", self.checked()["reasons"]["h"]["decision"])
        row.update(state="待核", refs=[])
        actual = self.checked()["reasons"]["h"]
        self.assertNotEqual("route_candidate", actual["decision"])
        self.assertEqual("unconfirmed", actual["review"]["status"])

    def test_pair_survives_abstention(self):
        prior = self.data["facts"]["products"]["a"]["comparisons"]["b"]["reasons"]["h"]
        prior.update(state="收窄", refs=["r"])
        g = build.generate(self.data, self.keys, [])
        result = g["products"]["a"]["peers"]["b"]["reasons"]["h"]
        self.assertIsNone(result["review"])
        self.assertEqual("收窄", result["evidence_pair"]["scope"])
        audit.verify(g, self.data, self.keys, [])
        result["evidence_pair"]["right"][0]["text"] = "wrong"
        with self.assertRaises(ValueError):
            audit.verify(g, self.data, self.keys, [])

    def test_budget_and_unsupported_answers(self):
        ask = Mock(return_value={"rows": [[1, "输出速率", "输出速率"], [2, "输出速率", "输出速率"]]})
        self.assertFalse(build.review(self.data, self.keys, 0, ask))
        self.assertEqual(2, len(build.review(self.data, self.keys, 1, ask)))
        ask.assert_called_once()
        for output in (None, {}, {"rows": [[1, "输出速率", "输出速率"]]*2},
                       {"rows": [[1, "赢", 1, 1], [2, "同", -1, 1]]}):
            self.assertFalse(build.review(self.data, self.keys, 1, Mock(return_value=output)))
        self.assertFalse(build.review(self.data, self.keys, 1, Mock(side_effect=TimeoutError)))

    def test_only_unambiguous_rebinding(self):
        source = self.data["facts"]
        first = next(build.batches(self.data, ["a"], 1))[0]
        s, t, h = first[0]
        source["products"][s]["comparisons"][t]["reasons"][h].update(state="保留", refs=["r"])
        source["index"]["c"]["passages"]["r"]["text"] = "使用另一种方式"
        self.data["core"]["products"][s]["main"] = [t, "c"]
        items = [((s, "c", h), [1, "", first[1][2], ["使用另一种方式"]]), first]
        source["products"][s]["comparisons"]["c"] = deepcopy(source["products"][s]["comparisons"][t])
        self.assertEqual(t, build._bind(self.data, items, 1, "电动控制", "手动调节")[1])
        source["index"]["c"]["passages"]["r"]["text"] = "手动调节"
        self.assertIsNone(build._bind(self.data, items, 1, "电动控制", "手动调节"))

    def test_counter_evidence_and_abstention(self):
        for reply in (None, {}, {"rows": [[1, 2], [1, 1]]}, {"rows": [[0, 0], [3, 2], [1, True]]}):
            self.assertFalse(audit.alternate_methods(self.data, self.votes, Mock(return_value=reply)))
        self.assertFalse(audit.alternate_methods(self.data, self.votes, Mock(side_effect=TimeoutError)))
        ok = Mock(return_value={"rows": [[1, "电动", "手动", 1]]})
        self.assertEqual(self.votes, audit.alternate_methods(self.data, self.votes, ok))
        texts = ["新型多段温控阀自动30°C", "30°C多段温控阀调节"]
        for k, text in zip("ab", texts):
            self.data["facts"]["index"][k]["passages"]["r"]["text"] = text
        self.votes[0][3] = texts
        self.assertFalse(audit.screen(self.data, self.votes))
        for k, text in zip("ab", ("自动变速调节器", "采用自动变速调节技术")):
            self.data["facts"]["index"][k]["passages"]["r"]["text"] = text
        self.votes[0][3] = ["自动变速调节器", "采用自动变速调节技术"]
        self.assertFalse(audit.screen(self.data, self.votes))

    def test_reject_altered_result(self):
        graph = build.generate(self.data, self.keys, self.votes)
        for route, value in [("fields.q.lead", []), ("fields.q.emphasis", ["b"]),
                             ("peers.b.reasons.h.rates", []), ("peers.b.reasons.h.decision", "unique"),
                             ("peers.b.reasons.h.review.right", "bad"), ("peers.b.registration", {})]:
            changed = deepcopy(graph)
            row = changed["products"]["a"]
            for key in route.split(".")[:-1]:
                row = row[key]
            row[route.split(".")[-1]] = value
            with self.assertRaises(ValueError):
                audit.verify(changed, self.data, self.keys, self.votes)
        with self.assertRaises(ValueError):
            audit.verify(graph, self.data, self.keys, self.votes*2)
        with self.assertRaises(ValueError):
            build.generate(self.data, ["a", "a"], [])

    def test_frozen_core_and_review(self):
        with TemporaryDirectory() as tmp, patch.object(job.upstream, "inputs", return_value=self.data), \
                patch.object(job.upstream.audit, "verify", return_value={}):
            ws = Path(tmp)
            link = {"model": "fake"}
            for i, key in enumerate(("baseline", "evidence_plan", "field_plan", "peer_plan",
                                     "plan", "plan", "plan")):
                path = ws / (str(i) + ".json")
                link = {key: str(path), key + "_sha256": job.seal(path, link)}
            name = "core"
            version = job.upstream.program_hash()
            plan = ws / "plan.json"
            key = job.seal(plan, dict(link, action=job.upstream.ACTION, run_id=name, program_sha256=version,
                                      skus=self.keys))
            order = dict(action=job.upstream.ACTION, run_id=name, plan_sha256=key, stage="full", count=len(self.keys))
            folder = ws / "roles" / name
            folder.mkdir(parents=True)
            files = {k: job.seal(folder / (k + ".json"), self.data[which])
                     for k, which in (("graph", "core"), ("masks", "masks"))}
            manifest = folder / "manifest.json"
            digest = job.seal(manifest, dict(order=order, files=files, status="candidate", skus=self.keys,
                                             program_sha256=version, source={}, scope={}, counts={}))
            job.seal(ws / (name + "-order.json"), order)
            job.seal(ws / (name + "-ack.json"), job.receipt(order, digest))
            proof = dict(manifest=str(manifest), sha256=digest, decision="pass", reviewer="independent",
                         checks=dict.fromkeys(job.upstream.CHECKS, True))
            review = ws / "independent.json"
            cfg = dict(plan=str(plan), plan_sha256=key, manifest_sha256=digest, review_sha256=job.seal(review, proof))
            self.assertEqual("fake", job.inputs(cfg, ws)["model"])
            review.write_text("{}")
            with self.assertRaisesRegex(ValueError, "摘要"):
                job.inputs(cfg, ws)

    def test_signed_gate(self):
        with TemporaryDirectory() as tmp, patch.object(job, "inputs", return_value=self.data), \
                patch.object(job, "submit", register), patch.object(job.comparison_order, "bounded"):
            ws = Path(tmp)

            def launch(name, keys, proof=None, cap=0):
                plan = ws / name / "plan.json"
                plan.parent.mkdir()
                sha = job.seal(plan, dict(action=job.ACTION, run_id=name, skus=keys, commit="abc",
                                         program_sha256=job.program_hash(), pilot=proof, max_calls=cap, batches=0))
                job.execute(plan, sha, None, ws)
                return plan.parent / "differences" / name / "manifest.json"

            with self.assertRaisesRegex(ValueError, "先独立"):
                launch("blocked", self.keys)
            with self.assertRaisesRegex(ValueError, "预算"):
                launch("budget", ["a", "b"], cap=21)
            pilot = launch("pilot", ["a", "b"])
            path = ws / "check.json"
            sha = job.seal(path, dict(decision="pass", reviewer="independent", manifest=str(pilot),
                                      sha256=job.digest(pilot), checks=dict.fromkeys(job.CHECKS, True)))
            proof = dict(path=str(path), sha256=sha)
            result = launch("full", self.keys, proof)
            self.assertEqual(4, job.read(result)["counts"]["products"])
            (pilot.parent / "reviews.json").write_text("null")
            with self.assertRaisesRegex(ValueError, "摘要"):
                launch("tamper", self.keys, proof)
