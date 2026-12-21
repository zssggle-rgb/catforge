"""Synthetic category, no remote or model dependency."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import driver_basis as build
import driver_basis_check as audit
import driver_basis_order as job
from test_role_facts import register


def fixture():
    scope = dict(category_code="sample", project_id="test", version="v")
    facts = dict(index={}, products={}, topics={"q": {}, "x": {}}, drivers={"k": "续航", "j": "便携"})
    data = dict(scope=scope, facts=facts, ground=dict(products={}, benefits=dict(catalogue={"f": {}})),
                nodes={}, pins={}, docs={}, diff=dict(products={}))
    for s in ("a", "b", "c"):
        sid = s + "/r"
        identity = data["nodes"][s] = dict(sku=s, brand=s)
        text = "低负载续航" + s
        quote = dict(text=text, evidence_id=s, slot="u")
        path = dict(reasons=["h"], basis="standard", standards=[sid], claims=[])
        benefit = dict(ref="i", evidence_id=s, basis="shared", anchor="续航", reasons=["h"], standards=[sid])
        need = dict(question="一次充电能用多久", compare="连续运行", refs=["i"])
        node = dict(identity=identity, source_sha256=s, passages={"i": quote}, standards={sid: dict(need, codes=["k"])},
                    parameters={"p": dict(raw="-", evidence_id="dim")}, conflicts=[],
                    reasons={"h": dict(text="耐用", role="核心", refs=["i"], standards=[sid])},
                    fields={"q": dict(active=["h"], paths={"k": path}, config=["p"], level="lead", held=[])},
                    benefits={"q": dict(paths={"f": benefit})})
        facts["index"][s] = node
        data["ground"]["products"][s] = dict(identity=identity, source_sha256=s, factors={
            "k": dict(standards=[sid], claims=[]), "j": dict(standards=[], claims=["i"])})
        point = dict(name="低功耗", benefit="延长使用", technology=["i"], function=[], performance=[],
                     lead=[], basis=["i"], parameters=["p"])
        slots = {"u": dict(kind="claim", title="低负载", description=text, evidence_id=s),
                 "v": dict(kind="audience_text", title="经常出差")}
        rows = {"r": dict(edges={"sp": dict(anchors=["i"])})}
        values = dict(product=dict(points={"sp": point}, position={}), demand=dict(directions={"r": need}),
                      links=dict(rows=rows, held={}), facts=dict(source_slots=slots))
        data["docs"][s] = dict(identity=identity, source_sha256=s, passages={"i": ["u", text]},
                               groups={k: dict(value=v) for k, v in values.items()})
        data["diff"]["products"][s] = dict(peers={})
    reason = dict(inherited="未排入", evidence_pair=None, rates=[], review=None, context_leads=[])
    data["diff"]["products"]["a"]["peers"]["b"] = dict(relation={}, registration={}, reasons={"h": reason})
    facts["products"]["a"] = dict(comparisons={"b": dict(reasons={"h": dict(check=None, refs=[])}, counter=[])})
    return data


class TestDriverBasis(TestCase):
    def setUp(self):
        self.data = fixture()
        self.node = self.data["facts"]["index"]["b"]

    def build(self):
        result = build.generate(self.data, ["a"])
        audit.verify(result, self.data, ["a"])
        return result

    def test_readback(self):
        graph = self.build()
        self.assertEqual(set(graph["profiles"]), {"a", "b"})
        view = build.compare_reason(graph, "a", "b", "h")
        self.assertEqual(view["material"]["tier"], "standard")
        self.assertEqual(view["right"]["evidence"]["original"]["u"]["title"], "低负载")
        self.assertEqual(build.card(graph, "a", "k")["parameters"]["p"]["state"], "unknown")
        self.assertEqual(build.card(graph, "b", "j")["state"], "lead_only")
        self.assertNotIn("v", graph["profiles"]["a"]["sources"])
        self.assertEqual(build.generate(self.data, "abc"), build.generate(self.data, "cba"))
        with self.assertRaises(ValueError):
            build.generate(self.data, "aa")

    def test_disputed_and_no_promotion(self):
        path = self.node["fields"]["q"]["paths"]["k"]
        path["basis"] = "disputed"
        self.assertEqual(build.compare_reason(self.build(), "a", "b", "h")["material"]["tier"], "benefit")
        self.node["benefits"]["q"]["paths"]["f"]["basis"] = "local"
        row = build.compare_reason(self.build(), "a", "b", "h")["material"]
        self.assertEqual(row["tier"], "topic")
        self.assertTrue(row["local_standards"])
        self.node["fields"]["x"] = self.node["fields"].pop("q")
        view = self.build()["comparisons"]["a"]["b"]
        self.assertEqual(view["right_only_topics"], ["x"])
        self.assertEqual(view["reasons"]["h"]["tier"], "unknown")

    def test_ambiguous_claim_keeps_original_local_point(self):
        self.data["ground"]["products"]["a"]["factors"]["k"]["claims"] = ["i"]
        result = self.build()
        view = build.card(result, "a", "j")
        self.assertEqual(view["claim_leads"]["i"]["also_indexed_as"], ["续航"])
        self.assertEqual(view["claim_leads"]["i"]["point_context"]["sp"]["name"], "低功耗")
        self.assertFalse(view["standards"])
        self.assertFalse(view["points"])
        result["profiles"]["b"]["claim_context"]["i"]["factors"].pop()
        with self.assertRaises(ValueError):
            audit.verify(result, self.data, ["a"])

    def test_other_route_without_copying_evidence(self):
        self.node["standards"]["b/r"]["codes"] = ["j"]
        self.node["fields"]["q"]["paths"] = {}
        self.data["ground"]["products"]["b"]["factors"] = {"j": dict(standards=["b/r"], claims=[])}
        result = build.compare_driver(self.build(), "a", "b", "k")
        self.assertEqual(result["right"]["state"], "unknown")
        self.assertEqual(result["shared_benefit_leads"][0]["other_codes"], ["j"])

    def test_preserve_conflict_and_orphans(self):
        self.node["conflicts"] = [dict(field="p", slot="u")]
        self.node["reasons"]["h"]["standards"] = []
        self.node["fields"]["q"]["paths"].clear()
        self.node["fields"]["q"]["held"] = ["k"]
        self.node["standards"]["b/r"]["codes"] = []
        self.data["ground"]["products"]["b"]["factors"]["k"].update(standards=[], claims=["i"])
        graph = self.build()
        self.assertEqual(graph["profiles"]["b"]["unassigned"], dict(reasons=["h"], standards=["b/r"]))
        self.assertEqual(build.card(graph, "b", "k")["held_topics"], ["q"])
        self.assertTrue(build.card(graph, "b", "k")["evidence"]["conflicts"])

    def test_weak_paths_are_not_support(self):
        self.node["fields"]["q"]["paths"].clear()
        self.node["benefits"]["q"]["paths"].clear()
        self.node["standards"]["b/r"]["codes"] = ["j"]
        factors = {"j": dict(standards=["b/r"], claims=["i"])}
        self.data["ground"]["products"]["b"]["factors"] = factors
        row = build.compare_reason(self.build(), "a", "b", "h")
        self.assertEqual(row["reading"]["basis"], "topic")
        self.assertFalse(row["right"]["evidence"]["excerpts"])
        self.assertEqual(row["right"]["leads"]["excerpts"]["i"]["evidence_id"], "b")
        self.data["diff"]["products"]["a"]["peers"]["b"]["registration"]["p"] = dict(topics=["q"])
        self.assertEqual(self.build()["comparisons"]["a"]["b"]["readings"]["h"]["basis"], "configuration")
        factors["k"] = dict(standards=[], claims=["i"])
        graph = self.build()
        row = build.compare_reason(graph, "a", "b", "h")
        self.assertEqual(row["reading"]["basis"], "claim")
        self.assertEqual(row["reading"]["claims"], {"k": ["i"]})
        self.assertFalse(row["right"]["evidence"]["original"])
        self.assertEqual(build.compare_pair(graph, "a", "b")["reasons"]["h"]["lead_refs"], ["i"])

    def test_withdrawn_and_pending_stay_in_history(self):
        for state in ("撤回", "待核"):
            self.data["facts"]["products"]["a"]["comparisons"]["b"]["reasons"]["h"]["refs"] = ["i"]
            self.data["diff"]["products"]["a"]["peers"]["b"]["reasons"]["h"]["inherited"] = state
            graph = self.build()
            view = build.compare_reason(graph, "a", "b", "h")
            self.assertFalse(view["right"]["evidence"]["original"])
            self.assertFalse(view["right"]["leads"]["original"])
            self.assertEqual(view["right"]["review_only"]["original"]["u"]["evidence_id"], "b")
            self.assertFalse(build.compare_pair(graph, "a", "b")["right_sources"])
            self.assertFalse(build.compare_pair(graph, "a", "b")["reasons"]["h"]["recheck_only"])

    def test_unaligned_narrowed_reading_is_visible_only_for_recheck(self):
        self.node["fields"]["q"]["paths"].clear()
        self.node["benefits"]["q"]["paths"].clear()
        self.node["standards"]["b/r"]["codes"] = []
        self.data["ground"]["products"]["b"]["factors"] = {"j": dict(standards=[], claims=["i"])}
        self.data["facts"]["products"]["a"]["comparisons"]["b"]["reasons"]["h"]["refs"] = ["i"]
        self.data["diff"]["products"]["a"]["peers"]["b"]["reasons"]["h"].update(
            inherited="收窄", evidence_pair={k: [dict(ref="i", source=s, text="低负载续航" + s)]
                                             for k, s in (("left", "a"), ("right", "b"))})
        view = build.compare_pair(self.build(), "a", "b")["reasons"]["h"]
        self.assertFalse(view["right_refs"] or view["leads_only"])
        self.assertEqual(view["recheck_only"]["u"]["description"], "低负载续航b")

    def test_review_keeps_separate_supported_excerpt_in_same_slot(self):
        self.node["passages"]["other"] = dict(slot="u", text="不同工况", evidence_id="b")
        self.data["docs"]["b"]["passages"]["other"] = ["u", "不同工况"]
        self.data["facts"]["products"]["a"]["comparisons"]["b"]["reasons"]["h"]["refs"] = ["other"]
        self.data["diff"]["products"]["a"]["peers"]["b"]["reasons"]["h"]["inherited"] = "待核"
        graph = self.build()
        right = build.compare_reason(graph, "a", "b", "h")["right"]
        self.assertEqual(set(right["evidence"]["excerpts"]), {"i"})
        self.assertFalse(right["evidence"]["original"])
        self.assertIn("u", right["review_only"]["original"])
        section = build.compare_pair(graph, "a", "b")["right_sources"]["u"]
        self.assertIsNone(section["text"])
        self.assertEqual(section["excerpts"], {"i": "低负载续航b"})

    def test_opponent_lead_without_reverse_edge(self):
        self.node["fields"]["x"] = self.node["fields"].pop("q")
        graph = self.build()
        view = build.compare_pair(graph, "a", "b")
        self.assertEqual(view["right_only"]["x"]["reasons"]["h"]["refs"], ["i"])
        self.assertIn("q", view["left_only"])
        with self.assertRaises(KeyError):
            build.compare_pair(graph, "b", "a")
        graph["schema"] = "driver-basis-v1"
        graph["comparisons"]["a"]["b"].pop("readings")
        self.assertEqual(build.compare_pair(graph, "a", "b"), view)

    def test_multiple_standards_stay_grouped(self):
        self.node["standards"]["b/other"] = dict(self.node["standards"]["b/r"], compare="高负载工作时间")
        self.data["docs"]["b"]["groups"]["demand"]["value"]["directions"]["other"] = dict(
            self.node["standards"]["b/other"])
        self.data["ground"]["products"]["b"]["factors"]["k"]["standards"].append("b/other")
        view = build.compare_reason(self.build(), "a", "b", "h")
        self.assertTrue(view["reading"]["multiple"])
        self.assertEqual(len(view["criteria"]), 1)
        self.assertEqual(len(view["criteria"][0]["right"]), 2)

    def test_independent_check_reads_actual_response(self):
        graph = self.build()
        brief = deepcopy(build.compare_pair(graph, "a", "b"))
        brief["right_sources"]["u"]["text"] = "错用另一款原文"
        with patch.object(build, "compare_pair", return_value=brief), self.assertRaises(ValueError):
            audit.verify(graph, self.data, ["a"])
        view = deepcopy(build.compare_reason(graph, "a", "b", "h"))
        view["right"]["evidence"]["excerpts"].clear()
        with patch.object(build, "compare_reason", return_value=view), self.assertRaises(ValueError):
            audit.verify(graph, self.data, ["a"])
        graph["comparisons"]["a"]["b"]["readings"]["h"]["basis"] = "unknown"
        with self.assertRaises(ValueError):
            audit.verify(graph, self.data, ["a"])

    def test_tamper(self):
        original = self.build()
        for mutate in (lambda g: g["profiles"]["a"]["cards"].pop("j"),
                       lambda g: g["profiles"]["b"]["sources"]["u"].update(title="任意条件"),
                       lambda g: g["comparisons"]["a"]["b"]["reasons"]["h"].update(tier="prior"),
                       lambda g: g["comparisons"]["a"]["b"].update(union=[])):
            graph = deepcopy(original)
            mutate(graph)
            with self.assertRaises(ValueError):
                audit.verify(graph, self.data, ["a"])

    def test_sealed_dispatch(self):
        with TemporaryDirectory() as tmp, patch.object(job, "inputs", return_value=self.data), patch.object(
                job, "submit", side_effect=register):
            root = Path(tmp)
            cfg = dict(action=job.ACTION, program_sha256=job.program_hash(), run_id="demo", skus=["a", "b"], commit="dev")
            path = root / "plan.json"
            job.execute(path, job.seal(path, cfg), None, root)
            manifest = root / "basis/demo/manifest.json"
            self.assertEqual(job.read(manifest)["model_calls"], 0)
            cfg.update(run_id="all", skus=["a", "b", "c"])
            second = root / "full.json"
            with self.assertRaises(ValueError):
                job.execute(second, job.seal(second, cfg), None, root)
            review = root / "review.json"
            approval = dict(decision="pass", reviewer="test", checks=dict.fromkeys(job.CHECKS, True),
                            manifest=str(manifest), sha256=job.digest(manifest))
            cfg["pilot"] = dict(path=str(review), sha256=job.seal(review, approval))
            final = root / "approved.json"
            job.execute(final, job.seal(final, cfg), None, root)
            self.assertEqual(job.read(root / "basis/all/manifest.json")["counts"]["skus"], 3)
