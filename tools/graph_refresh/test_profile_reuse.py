"""Synthetic category, two source systems, adversarial overlays, no network."""
import copy
import unittest
from unittest.mock import patch

from tools.fact_graph.review import hash_of

from .profile_reuse import build, project
from .reuse_check import verify
from .reuse_review import collect, prompts, readings, votes


def baseline():
    old = dict(sku="X", period="p", row_id=31, claims=[
        dict(slot=5, title="续航", description="支持备用电源切换", tag="")],
        attributes={"switch": "未登记"}, attribute_digest="old")
    incoming = dict(old, attributes={"switch": "有"}, row_id=98, attribute_digest="new",
                    claims=[dict(old["claims"][0], tag="备用电源")])
    change = dict(sku="X", action="local_evidence", slots=[5], fields={"switch": ["未登记", "有"]},
                  boundaries={"switch": {"label": "切换供电", "meaning": "可用备用电源"}},
                  existing_directions=[["X", "Y"], ["Y", "X"]], field_review=[], evidence_id="receipt")
    data = dict(old["claims"][0], period="p", row_id=9, source_table="source")
    quote = dict(slot=5, fact_id="A", ref="E5", row_id=9, excerpt="备用电源", source_table="source",
                 evidence_id="source:9:5")
    definition = dict(field="switch", relation="字段定义", raw="未登记", sku="X")

    def node(key, category, **values):
        return dict(id=key, key=["proj", "C", key], kind=category, data=dict(values, model_code="X"),
                    evidence=dict(table="source"))

    facts = [node("X", "sku", registered_brand={"brand_name": "B"}, model_name="G"),
             node("A", "selling_point", **data), node("P", "parameter", field="switch", raw="未登记")]
    edges = [dict(anchor="X", peer="Y", decision=dict(required="可换电"), reason="便携"),
             dict(anchor="Y", peer="X", decision=dict(gain="可以换电"), reason="备用")]
    base = dict(source=dict(project_id="proj", category_code="C"), impact=change, before=old,
                product=dict(profile=incoming, positioning=[], model="G", brand="B"),
                facts=facts, definitions=[dict(parameter="P", edge=dict(evidence=[definition], **{"from": "P"}))],
                direct=[], points={"a": dict(sku="X", model="G", _references=[quote])}, choices=edges, expert=None)
    return dict(schema="reuse-input/v1", roots={"C": {"count": 8}}, products=[base])


def review(snapshot, **kwargs):
    def answer(prompt, config):
        if "supports" in prompt:
            return {"switch": dict(brief="一致", supports=["E5"], conflict=[])}
        return {"switch": dict(brief="供电", same=["换电"], near=["供电"])}
    return collect(snapshot, "mock", kwargs.get("ask", answer))


class TestReuse(unittest.TestCase):
    def setUp(self):
        self.frozen = baseline()
        self.base = self.frozen["products"][0]

    def replay(self, **kw):
        self.answers = review(self.frozen, **kw)
        trial = build(self.frozen, self.answers)
        self.receipt = verify(self.frozen, self.answers, trial)
        return trial

    def test_replay_and_local_edit(self):
        backup = copy.deepcopy(self.frozen)
        trial = self.replay()
        self.assertEqual(trial, self.replay())
        self.assertEqual(self.receipt["protected"], 7)
        self.assertEqual(self.receipt["directions"], {"condition": 1, "tradeoff": 1})
        self.assertEqual(self.receipt["updates"], {"corroboration": 1})
        row = trial["products"][0]
        rendered = project(self.base, row)
        self.assertEqual(rendered["profile"]["claims"][0]["tag"], "")
        self.assertEqual(rendered["definitions"][0]["edge"]["evidence"][0]["raw"], "有")
        self.assertEqual(row["references"]["E5"]["current"], 98)
        self.assertEqual(backup, self.frozen)

    def test_local_hold(self):
        for cause in ("direct", "definitions", "unknown", "conflict", "bad_ref"):
            with self.subTest(cause=cause):
                self.setUp()
                if cause == "direct":
                    self.base["direct"].append({"parameter": "P"})
                if cause == "definitions":
                    self.base["definitions"] = []
                if cause == "unknown":
                    self.base["impact"]["field_review"] = ["switch"]
                    self.base["impact"]["fields"]["switch"][1] = None
                    self.base["product"]["profile"]["attributes"]["switch"] = None
                self.answers = review(self.frozen)
                for reading in self.answers["readings"].values():
                    vote = reading["reply"]["switch"]
                    if "supports" in vote and cause in ("conflict", "bad_ref"):
                        vote.update(supports=[], conflict=["E5" if cause == "conflict" else "E7"])
                trial = build(self.frozen, self.answers)
                self.assertEqual(verify(self.frozen, self.answers, trial)["updates"], {"hold": 1})
                self.assertEqual(project(self.base, trial["products"][0])["profile"], self.base["before"])

    def test_broken_model_cannot_invent_evidence(self):
        trial = self.replay(ask=lambda *_: {"other": {}})
        self.assertEqual(self.receipt["directions"], {"review": 2})
        self.assertEqual(self.receipt["updates"], {"hold": 1})
        self.assertFalse(trial["products"][0]["updates"]["switch"]["supporting_slots"])
        for item in self.answers["readings"].values():
            item["prompt"] = "other"
        with self.assertRaises(ValueError):
            votes(self.base, self.answers)

    def test_missing_comparison_keeps_other_artifacts(self):
        def partial(prompt, config):
            if config["reasoning"]:
                raise TimeoutError("do not retain provider detail")
            return {"switch": dict(brief="没有明确表述", supports=[], conflict=[])}
        self.replay(ask=partial)
        self.assertNotIn("provider detail", str(self.answers))
        self.assertEqual(self.receipt["directions"], {"review": 2})
        self.assertEqual(self.receipt["updates"], {"registration": 1})
        calls = []
        def recover(prompt, config):
            calls.append(config["reasoning"])
            return {"switch": dict(brief="供电", same=["换电"], near=[])}

        good = collect(self.frozen, "mock", recover, self.answers)
        self.assertEqual(collect(self.frozen, "mock", recover, good), good)
        self.assertEqual(calls, [True])
        with self.assertRaises(ValueError):
            collect(self.frozen, "other", recover, good)
        with self.assertRaises(ValueError):
            collect(dict(self.frozen, batch="other"), "mock", recover, good)
        next(iter(good["readings"].values()))["prompt"] = "foreign"
        with self.assertRaises(ValueError):
            collect(self.frozen, "mock", recover, good)

    def test_shared_terms_not_shared_claims(self):
        sibling = copy.deepcopy(self.base)
        sibling["choices"][0]["decision"]["required"] = "备用供电"
        sibling["before"]["claims"][0]["description"] = "短途"
        self.frozen["products"].append(sibling)
        def tailor(prompt, config):
            if config["reasoning"]:
                return {"switch": dict(brief="取舍", same=["供电"] if "备用供电" in prompt else ["换电"], near=[])}
            return {"switch": dict(brief="来源", supports=[] if "短途" in prompt else ["E5"], conflict=[])}
        a = review(self.frozen, ask=tailor)
        one, two = readings(self.frozen, a)
        self.assertEqual(one["phrases"]["switch"]["same"], {"换电", "供电"})
        self.assertEqual(two["claims"]["switch"]["supports"], [])
        sibling["source"]["category_code"] = "different"
        self.assertEqual(readings(self.frozen, review(self.frozen, ask=tailor))[0]["phrases"]["switch"]["same"],
                         {"换电"})

    def test_label_only_and_expert_binding(self):
        base = self.base
        base["impact"].update(fields={}, boundaries={}, existing_directions=[], action="reuse")
        base["product"]["profile"]["attributes"] = base["before"]["attributes"]
        base["choices"] = []
        source = dict(base["before"]["claims"][0], kind="selling_point", row_id=15,
                      evidence_id="model_point_comparison:15:5")
        base["expert"] = dict(profile=dict(identity=dict(base["source"], sku="X", model="G", brand="B"),
                                           sources={"E5": source}, audiences={}, held_links={"r": "pending"}))
        self.assertEqual(prompts(base), {})
        trial = self.replay(ask=lambda *_: self.fail("unexpected call"))
        self.assertEqual(trial["products"][0]["references"]["E5"]["expert"], source["evidence_id"])
        base["expert"]["profile"]["identity"]["sku"] = "Y"
        with self.assertRaises(ValueError):
            self.replay()

    def test_changed_source_even_with_fresh_seal(self):
        for key, value in [("row_id", 77), ("description", "different"), ("period", "q"), ("model_code", "Z")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.setUp()
                self.base["facts"][1]["data"][key] = value
                self.replay()

    def test_tampered_target_and_other_products(self):
        trial = self.replay()
        for key, value in (("comparisons", []), ("labels", []), ("updates", {}),
                           ("review_status", "approved"), ("references", {}), ("rank", 1)):
            with self.subTest(key=key), self.assertRaises((KeyError, ValueError)):
                bad = copy.deepcopy(trial)
                bad["products"][0][key] = value
                verify(self.frozen, self.answers, bad)
        with self.assertRaises(ValueError):
            verify(self.frozen, self.answers, dict(trial, roots={}))
        with self.assertRaises(ValueError):
            verify(self.frozen, dict(self.answers, input=hash_of("other")), trial)

    def test_actual_rendered_corruption(self):
        trial = self.replay()
        for key in ("profile", "points", "definitions", "choices"):
            obj = project(self.base, trial["products"][0])
            if key == "definitions":
                obj[key][0]["edge"]["evidence"][0]["raw"] = "未登记"
            elif key == "profile":
                obj[key]["claims"][0]["tag"] = "冒充性能"
            else:
                obj[key].clear()
            with self.subTest(key=key), patch("tools.graph_refresh.reuse_check.project", return_value=obj), \
                    self.assertRaises(ValueError):
                verify(self.frozen, self.answers, trial)
