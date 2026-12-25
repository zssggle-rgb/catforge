"""No provider requests, product-specific constants or private fixtures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ownership_audit import adjudicate, decision, main, missing_amounts, replay_review, report
from ownership_cases import collect, inventory
from ownership_review import decode, examine, needs_counter, pages, review
from run import digest, fingerprint, write_state


def material(raw="无"):
    slots = {"X": dict(kind="positioning", title="双机套装", description="", evidence_id="x"),
             "Y": dict(kind="selling_point", title="输出", description="可另购模组输出图像", evidence_id="y")}
    params = {"P.a": dict(field="a", raw=raw, evidence_id="p")}
    facts = dict(source_slots=slots, parameters=params, unknown={},
                 origins={k: dict(source_file_id="file", raw_row_id=11) for k in ["X", "Y", "P.a"]})
    groups = dict(facts=dict(value=facts), product=dict(value=dict(points={"S": dict(
        benefit="输出图像", basis=["Y.1"])})), reasons=dict(value=dict(
            whole={"H": dict(text="本机输出", sources=["Y.1"])})))
    doc = dict(identity=dict(sku="item"), source_sha256="src", groups=groups,
               passages={"Y.1": ["Y", "输出图像"]})
    fields = {"a": dict(label="是否输出", status="已确认")}
    topics = {"T": dict(name="随时输出", question="能独立输出吗", compare="输出质量")}
    member = dict(source_sha256="src", links={"T": dict(level="option", evidence=[
        dict(reason="H", refs=["Y.1"], recovered=True)])})
    return doc, fields, topics, member


def vote(i=1, slot="Y", quote="输出图像"):
    return [i, "组", "配", "足", "留", slot, quote, "组合提供"]


class SourceTests(TestCase):
    def test_not_inferred_from_unknown(self):
        for value in ["-", None, "", "有", 0]:
            cases = collect(*material(value))
            self.assertEqual([c["target"] for c in cases], ["Y"])
        doc, fields, topics, member = material()
        for status in ["待核", ""]:
            fields["a"]["status"] = status
            self.assertEqual(len(collect(doc, fields, topics, member)), 1)

    def test_raw_negative_and_recovery(self):
        for value in [False, "无", "否"]:
            point, edge = collect(*material(value))
            self.assertEqual(point["triggers"], ["condition", "bundle"])
            self.assertEqual(edge["recovered"], ["H"])
            self.assertNotIn("recovered", edge["packet"])
            self.assertEqual(edge["provenance"]["Y"]["row"], 11)
            self.assertEqual(edge["packet"]["登记"]["P.a"][1], value)

    def test_unsupported_sources(self):
        doc, fields, topics, member = material()
        member["links"]["T"]["evidence"][0]["refs"] = ["Y.9"]
        with self.assertRaises(ValueError):
            collect(doc, fields, topics, member)
        doc["passages"]["Y.1"][1] = "没有此句"
        with self.assertRaises(ValueError):
            collect(doc, fields, topics, member)

    def test_independent_components(self):
        doc, fields, topics, member = material(None)
        f = doc["groups"]["facts"]["value"]
        f["source_slots"]["X"]["title"] = "一体产品"
        f["source_slots"]["Y"]["description"] = "输出图像，含2W组件和6W主机（占比75%）"
        point, = collect(doc, fields, topics, member)
        self.assertEqual(point["triggers"], ["measurement"])
        self.assertTrue(needs_counter(point))
        f["source_slots"]["Y"]["description"] = "输出图像"
        self.assertFalse(collect(doc, fields, topics, member))


class ReviewTests(TestCase):
    def setUp(self):
        self.p, self.t = collect(*material())
        self.cases = {"p": self.p, "t": self.t}
        self.v = decode(dict(items=[vote()]), ["t"], self.cases)["t"]

    def test_only_concordant_distinct_citations(self):
        self.t["packet"]["原栏"]["Z"] = "输出图像"
        for broken in [vote(), vote(1, "Z", "不在原文"), [1, "混", *vote(1, "Z")[2:]], [1, None], [1]]:
            rows = decode(dict(items=[vote(), broken, vote(2)]), ["t", "p"], self.cases)
            self.assertIsNone(rows["t"])
            self.assertTrue(rows["p"])
        v = decode(dict(items=[vote(), vote(1, "Z")]), ["t"], self.cases)["t"]
        self.assertEqual(len(v["citations"]), 2)

    def test_ref_resolution_and_indexed_retry(self):
        v = decode(dict(items=[vote(slot="Y.1", quote="")]), ["t"], self.cases, True)["t"]
        self.assertEqual(v["citations"][0]["slot"], "Y")
        self.assertIn("可另购", v["citations"][0]["quote"])
        for row in [vote(slot="Z.1"), [True, *vote()[1:]], [1, "假", *vote()[2:]], vote(quote="无原文")]:
            self.assertFalse(decode(dict(items=[row]), ["t"], self.cases)["t"])

    def test_product_can_retain_while_market_is_restricted(self):
        self.assertEqual(decision(self.t, self.v), "restrict")
        self.assertEqual(decision(self.p, self.v), "bounded")
        self.assertEqual(adjudicate(self.t, [self.v, None])["result"], "unknown")
        free = dict(self.v, owner="机", condition="自")
        self.assertEqual(decision(self.p, free), "retain")
        self.assertEqual(adjudicate(self.t, [self.v, free])["confidence"], "disputed")
        self.assertEqual(adjudicate(self.p, [self.v, free])["confidence"], "scope_only")
        conflict = dict(free, extent="冲")
        self.assertEqual(adjudicate(self.t, [self.v, conflict])["confidence"], "risk_only")
        self.assertEqual(decision(self.p, dict(free, action="查")), "verify")
        self.assertEqual(decision(self.p, dict(free, extent="偏")), "restrict")
        self.assertEqual(decision(self.p, dict(free, extent="疑")), "verify")
        self.t["level"] = "review"
        self.assertEqual(adjudicate(self.t, [self.v])["use"], "held")

    def test_local_retry_and_order_independence(self):
        def ask(stage, prompt, data):
            return dict(items=[vote()] if stage == "ownership" else [vote(quote="")])
        (a, b), repairs = examine(self.cases, ask, 1)
        self.assertEqual([len(r) for r in repairs], [1, 1])
        self.assertTrue(all(a.values()) and all(b.values()))
        d = dict(cases=self.cases, coverage={"sku": dict(slots=2, links=1, selected=2)})
        one = report(d, "fake", ask, 1)
        rev = dict(reversed(list(self.cases.items())))
        self.assertEqual(one, report(dict(d, cases=rev), "fake", ask, 2))
        self.assertFalse(one["publishable"])

    def test_never_sum_or_convert_without_a_source(self):
        p = self.p["packet"]
        p["原栏"] = {"Y": "模块7.0 W，支架5W，强度0.85，效率80％"}
        p["利益"] = {"s": "单机12W", "a": "模块7w，效率80%", "b": "强度1.85"}
        p["购买理由"] = {"h": ["支架5kW", []]}
        self.assertEqual(missing_amounts(self.p), {"s": ["12W"], "b": ["1.85"], "h": ["5kW"]})
        row = adjudicate(self.p, [self.v, self.v])
        self.assertEqual((row["result"], row["confidence"]), ("verify", "unanchored"))
        self.assertEqual(adjudicate(self.p, [None])["result"], "unknown")
        self.assertEqual(adjudicate(self.p, [dict(self.v, action="收")])["result"], "restrict")

    def test_missing_or_oversize_is_not_a_pass(self):
        def fail(*args):
            raise json.JSONDecodeError("partial", "", 0)
        self.assertFalse(any(review(self.cases, fail, 0, 1).values()))
        with self.assertRaises(ValueError):
            review(self.cases, fail, 0, 6)
        self.p["packet"]["原栏"]["Y"] = "x" * 20000
        self.assertEqual(len(list(pages(self.cases, 0))), 2)
        self.assertEqual(review({"p": self.p}, self.fail, 0, 1), {"p": None})


class ReplayTests(TestCase):
    def test_recorded_failure_is_not_an_arbitrary_missing_cache(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = fingerprint(["fake", "ownership", "prompt\n[]"])
            for i in range(2):
                with self.assertRaises(FileNotFoundError):
                    replay_review(root, "fake")("ownership", "prompt", [])
                write_state(root / f"attempt-{i}.json",
                            dict(prompt=key, stage="ownership", error="JSONDecodeError"))
            self.assertEqual(replay_review(root, "fake")("ownership", "prompt", []), {})
            with self.assertRaises(FileNotFoundError):
                replay_review(root, "fake")("ownership", "another prompt", [])
            write_state(root / (key + ".json"),
                        dict(prompt=key, stage="ownership", sha256="invalid", answer={}))
            with self.assertRaises(ValueError):
                replay_review(root, "fake")("ownership", "prompt", [])

    def test_offline_cli_and_mixed_versions(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "intake").mkdir()

            def put(name, data):
                path = root / (name + ".json")
                write_state(path, data)
                return digest(path)

            doc, fields, topics, member = material()
            scope = dict(project_id="test", category_code="new", version="r")
            scope["dictionary_sha256"] = put("fields", dict(scope, fields=fields))
            doc["identity"].update(scope)
            item = put("intake/sku-item", doc)
            intake = put("intake/manifest", dict(accepted={"item": dict(sha256=item)}))
            graph = put("purposes", dict(scope=scope, topics=topics, products={"item": member}))
            snap = put("snapshot", dict(scope=scope, edition="version", products={"item": dict(source="src")},
                       assets=dict(intake=dict(sha256=intake), purposes=dict(files=dict(graph=graph)))))
            sha = put("isolated", dict(source=snap, scope=scope, files=dict(purposes=graph)))
            data = inventory(root, snap)
            self.assertEqual(data, inventory(root, snap, (root / "isolated.json", sha)))
            with self.assertRaises(ValueError):
                inventory(root, "bad")
            path = root / "result.json"
            argv = ["audit", "--source", str(root), snap, "--model", "test", "--replay", str(root),
                    "--out", str(path)]
            with patch("sys.argv", argv), patch("ownership_audit.replay", return_value=lambda *a: {}):
                main()
                self.assertEqual(json.loads(path.read_text())["summary"]["outcomes"], {"unknown": 2})
                with self.assertRaises(ValueError):
                    main()
            put("intake/sku-item", {})
            with self.assertRaises(ValueError):
                inventory(root, snap)
