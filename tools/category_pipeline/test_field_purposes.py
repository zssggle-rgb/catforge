"""No external calls. A different category, including a market-only record."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

import field_audit
import field_links
import field_markets
import field_order
import field_purposes
import field_verify


def answer(stage, prompt, data):
    if stage == "field_boundaries":
        return {"items": {"1": {"contrast": "不拆", "jobs": []}}}
    if stage == "field_discovery":
        return {"purposes": [dict(name=name, question=name, compare=name, drivers=[1], signals=signal)
                             for name, signal in (("安静聆听", ["P1"]), ("出行续航", []))]}
    if stage == "field_members":
        ids = {name: str(i) for i, name, _ in data["purposes"]}
        return {"rows": [str(i) + " " + " ".join(ids.get(w, "0") for w in text.split())
                         for i, text in data["reasons"]]}
    return {}


class PurposeTests(TestCase):
    def test_refresh_reprojects_sealed_evidence_and_both_directions(self):
        from chain_check import verify_relations
        from chain_stages import refresh_relations
        d = deepcopy(self.data)
        d["scope"].update(brain_id="demo", source_id="test")
        d["skus"] = sorted(d["docs"])
        d["values"]["sources"] = {s: doc["source_sha256"] for s, doc in d["docs"].items()}
        d["facets"] = []
        d["roster"] = {s: dict(model_code=s, model_name=s, brand_name=s, own=s == "a", in_pool=True)
                       for s in d["skus"]}
        d["config"] = dict(market=dict(spec_fields=["type"], price_cuts=[300]))
        d["params"] = {s: dict(type="mini") for s in d["skus"]}
        d["weekly"] = [dict(model_code=s, period_label="26W01", channel="web",
                            quantity_units="1", amount_cny="100") for s in d["skus"]]
        full, _ = refresh_relations(d)
        partial = deepcopy(d)
        partial["weekly"] = partial["weekly"][:-1]
        prior, changed = refresh_relations(partial, full)
        self.assertIn("e", changed)
        self.assertIn("a", changed)
        restored, affected = refresh_relations(d, prior)
        self.assertEqual(changed, affected)
        self.assertEqual(restored, full)
        self.assertFalse(refresh_relations(d, full)[1])
        restored["peers"]["reverse"]["a"].append("a")
        with self.assertRaises(ValueError):
            verify_relations(restored, d)
        prior["markets"]["scope"]["brain_id"] = "other"
        with self.assertRaises(ValueError):
            refresh_relations(d, prior)
        d["audit"]["votes"].clear()
        with self.assertRaises(ValueError):
            refresh_relations(d)

    def setUp(self):
        scope = dict(project_id="p", category_code="AUDIO", version="v")
        docs, products, members = {}, {}, {}
        for sku in "abcdef":
            members[sku] = dict(segment="m" if sku != "e" else None, recent=dict(units=2, amount="5.40"))
            if sku == "f":
                continue
            whole = {}
            for i, name in enumerate(["安静聆听", "出行续航"], 1):
                if (sku == "c" and i == 1) or (sku == "d" and i == 2):
                    continue
                ref = "E1" if sku == "a" else "E" + str(i)
                whole["H" + str(i)] = dict(text=name, sources=[ref], standards=["R"],
                                            role="重要" if sku == "d" else "核心")
            docs[sku] = dict(source_sha256=sku, identity=dict(brand=sku), passages={"E1": ["x","原文"],
                             "E2": ["y","原句"]}, groups=dict(reasons=dict(value=dict(whole=whole))))
            products[sku] = dict(source_sha256=sku, questions={sku+"/R":dict(codes=["q"])},
                                 parameters={"P.noise":dict(raw="主动消噪" if sku == "c" else "无")})
        self.data = dict(scope=scope, pin="sealed", docs=docs, comparison=dict(scope=scope, products=products),
                         values=dict(scope=scope, sources=dict.fromkeys(docs), drivers=dict(q=dict(name="安静"))),
                         markets=dict(scope=scope,members=members, segments=dict(m=dict(skus=list("abcdf"),name="小型"))))
        self.graph = field_links.generate(self.data, answer, 1)
        self.segment = self.graph["segments"]["m"]
        self.k = next(k for k,v in self.graph["topics"].items() if v["name"] == "安静聆听")

    def check(self):
        return field_verify.verify(self.graph, self.data)

    def test_cooling_only_keeps_other_links_and_requires_registration_trace(self):
        d = self.data
        d["scope"]["category_code"] = "AC"
        params = d["comparison"]["products"]["a"]["parameters"]
        params["P.temperature"] = dict(raw="单冷", evidence_id="registration")
        topics = d["audit"]["topics"]
        topics[self.k]["name"] = "四季冷暖两用"
        import field_config
        self.assertIn(self.k, field_markets.project(d, topics, d["audit"]["votes"])["products"]["a"]["links"])
        field_config.enable(d)
        d["values"]["sources"]["market-only"] = "not-profiled"
        graph = field_markets.project(d, topics, d["audit"]["votes"])
        a, b = (graph["products"][k] for k in "ab")
        self.assertNotIn(self.k, a["links"])
        self.assertTrue(a["links"])
        self.assertIn(self.k, b["links"])
        self.assertEqual(a["incompatible"][self.k]["evidence_id"], "registration")
        field_audit.verify(graph, d)
        a["links"][self.k] = b["links"][self.k]
        with self.assertRaisesRegex(ValueError, "登记功能冲突"):
            field_audit.verify(graph, d)

    def test_subject_is_local_and_a_second_use_of_the_same_source_survives(self):
        import purpose_use
        data = self.data
        data["use_fields"] = {"noise": dict(label="是否消噪", status="已确认")}
        for sku, doc in data["docs"].items():
            slots = {k: dict(kind="selling_point", title="可选配" if sku == "a" else "原文")
                     for k in ("x", "y")}
            params = {"P.noise": dict(raw="否", field="noise")} if sku == "a" else {}
            doc["groups"]["facts"] = dict(value=dict(parameters=params, source_slots=slots, unknown=[]))
        calls = []

        def judge(stage, prompt, rows):
            calls.append(stage)
            if stage == "purpose_requirement":
                return {"rows": [[1, "必需", "需要对应能力"]]}
            return {"rows": [[i, "同", "单", "x", "直接"] for i, _ in rows]}

        purpose_use.attach(data, judge, 1)
        audit = data["audit"]
        self.assertIn("purpose_requirement", calls)
        self.graph = field_markets.project(data, audit["topics"], audit["votes"])
        self.check()
        self.assertNotIn(self.k, self.graph["products"]["a"]["links"])
        self.assertEqual(len(self.graph["products"]["a"]["links"]), 1)
        self.assertIn(self.k, self.graph["products"]["b"]["links"])
        purpose_use.attach(data, Mock(side_effect=AssertionError), 1)
        self.graph["products"]["a"]["links"][self.k] = self.graph["products"]["b"]["links"][self.k]
        with self.assertRaises(ValueError):
            self.check()
        data["docs"]["a"]["source_sha256"] = "changed"
        with self.assertRaises(ValueError):
            purpose_use.restrictions(data)

    def test_sparse_evidence_and_totals(self):
        self.assertEqual(self.check()["purposes"], 2)
        f = self.segment["fields"][self.k]
        self.assertEqual(f["lead"]["skus"],list("ab"))
        self.assertEqual(f["extended"]["skus"],list("abd"))
        self.assertEqual(f["review"],["c"])
        self.assertEqual(f["configuration"]["skus"],["c"])
        self.assertEqual(self.graph["unplaced"],["e"])
        self.assertEqual(self.segment["total"]["units"],10)
        self.assertEqual(self.segment["market_only"],["f"])
        self.assertEqual(self.segment["intersections"][0]["separate"],["b"])
        self.assertFalse(self.segment["intersections"][0]["narrows_both"])

    def test_removing_required_reference_downgrades(self):
        self.data["docs"]["a"]["passages"] = {}
        self.graph = field_links.generate(self.data, answer, 1)
        self.assertEqual(self.check()["missing_source"],2)
        self.assertNotIn(self.k,self.graph["products"]["a"]["links"])

    def test_overlap_must_not_earn_two_credits(self):
        self.segment["intersections"][0]["separate"].append("a")
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_configuration_promotion(self):
        self.graph["products"]["c"]["links"][self.k]["level"]="lead"
        with self.assertRaises(ValueError):
            self.check()

    def test_inflated_revenue(self):
        self.segment["fields"][self.k]["lead"]["amount"]="21.60"
        with self.assertRaises(ValueError):
            self.check()

    def test_overlapping_markets_do_not_hide_missing_edge(self):
        del self.graph["products"]["a"]["links"][self.k]
        with self.assertRaises(ValueError):
            self.check()

    def test_bad_vote_stays_unknown(self):
        self.assertTrue(all(v is None for v in field_purposes.classify(
            self.data["docs"],self.graph["topics"],{},Mock(return_value={"rows":["1 900","bad"]}),1).values()))
        with self.assertRaises(ValueError):
            field_purposes.catalogue(self.data["docs"],self.data["comparison"]["products"],
                                     self.data["values"],Mock(return_value={}))
        self.assertTrue(all(r["agrees"] is None for r in field_audit.challenge(
            self.graph,self.data,Mock(return_value=[]))))

    def test_replay_and_scope(self):
        self.data["accepted"]=deepcopy(self.data["audit"])
        self.data["docs"]=dict(reversed(self.data["docs"].items()))
        self.assertEqual(field_links.generate(self.data,Mock(side_effect=AssertionError),3),self.graph)
        self.data["scope"]={"category_code":"other"}
        with self.assertRaises(ValueError):
            self.check()

    def test_pilot_gate(self):
        with self.assertRaises(ValueError):
            field_order.approved({},dict(stage="full"),None)
        with self.assertRaises(ValueError):
            field_order.approved(dict(pilot=True),dict(stage="pilot"),None)
        self.assertEqual(field_order.approved({},dict(stage="pilot"),None),(None,0))

    def test_scoped_recovery_and_recheck(self):
        row = self.data["docs"]["a"]["groups"]["reasons"]["value"]["whole"]["H1"]
        row["text"] = "享受宁静"
        self.data["docs"]["a"]["passages"]["E1"][1] = "隔离外界噪声"
        self.graph = field_links.generate(self.data, answer, 1)
        self.assertEqual(self.check()["pending_core"], 1)

        def judge(stage, prompt, data):
            return dict(answers={str(i): ["安静聆听", "隔离外界噪声"] if text == "享受宁静"
                                 else ["安静聆听", "伪造的证据"] for i, text, _ in data["rows"]})

        review = field_audit.challenge(self.graph, self.data, judge)
        self.graph = field_markets.recover(self.data, review)
        self.assertEqual(self.check()["recovered_core"], 1)
        self.assertEqual(self.graph["products"]["a"]["links"][self.k]["level"], "option")
        self.assertNotIn("a", self.graph["segments"]["m"]["fields"][self.k]["lead"]["skus"])
        self.assertIn("a", self.graph["segments"]["m"]["fields"][self.k]["extended"]["skus"])
        self.assertEqual(set(self.data["audit"]["recoveries"]), {"a"})
        self.graph["products"]["a"]["recoveries"]["H1"]["quote"] = "伪造的证据"
        with self.assertRaises(ValueError):
            self.check()

    def test_split_does_not_duplicate_another_purchase_purpose(self):
        a = dict(name="收纳与便携", question="放得下且轻吗", compare="大小和重量")
        b = dict(name="随身轻巧", question="长时间携带是否轻便", compare="重量")
        split = {"items": {"1": {"contrast": "只需小体积", "jobs": [
            ["小体积", "能否放下", "大小", ""], ["轻便", "拿着轻吗", "重量", ""]]}}}
        reviewer = Mock(side_effect=[split, {"same": [{"ids": ["3", "2"], "why": "同一携带负担"}]}])
        out = field_audit.review_boundaries(dict(purposes=[a, b]), dict(parameters={}), reviewer)
        self.assertEqual([r["name"] for r in out["purposes"]], ["小体积", "随身轻巧"])

    def test_preserve_overlaps_invalid_groups_and_distinct_configurations(self):
        rows = [dict(name=name, question=name, compare=name) for name in ("轻便", "随身", "出差", "车载")]
        rows[-1]["signals"] = ["P1"]
        for groups in (None, [None, {"why": "x", "ids": [[], "1"]}],
                       [{"ids": ["1", "3"]}], [{"ids": ["4", "1"], "why": "x"}],
                       [{"ids": ["1", "2"], "why": "x"}, {"ids": ["3", "2"], "why": "y"}]):
            self.assertEqual(field_audit._distinct(rows, Mock(return_value={"same": groups})), rows)

    def test_malformed_split_keeps_original(self):
        row = dict(name="长途续航", question="多长时间", compare="工作时间")
        actual = field_audit.review_boundaries(dict(purposes=[row]), dict(parameters={}),
                                               Mock(return_value={"items": {"1": {"contrast":"x","jobs":[{}]}}}))
        self.assertEqual(actual["purposes"], [row])
