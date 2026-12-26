"""Offline only. Synthetic sources, model and SKU. No real product rules or prompts as answers."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from analysis import digest
from compact_acceptance import inspect
from compact_calls import Incomplete, Ledger, VERSION, present, validate_policy
from compact_projection import anchors
from compact_readings import indexed, slices, supplement
from product_material import fingerprint
from sku_checkpoint import CheckpointError, atomic, read
import test_sku_batch


class RefreshTests(TestCase):
    def test_prompt_and_identity_must_match(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin = dict(project_id="project", category_code="TV", version="v", dictionary_sha256="abc",
                          sku="s", brand="b", model="m", manifest="before")
            key = fingerprint([VERSION, "engine", origin, {}, "read", "claim"])
            response = dict(key=key, answer=["ok"], sha=fingerprint(["ok"]))
            saved = dict(sku="s", pipeline=VERSION, steps={key: fingerprint(response)})
            atomic(root / "receipt.json", saved)
            atomic(root / "origin.json", dict(receipt=fingerprint(saved), identity=origin))
            path = root / "calls" / (key + ".json")
            atomic(path, response)
            opts = dict(version=VERSION)
            with self.assertRaises(ValueError):
                Ledger(root / "denied", "engine", dict(origin, brand="x"), opts, None, reuse=root)
            job = Ledger(root / "new", "engine", dict(origin, manifest="next"), opts, None, reuse=root)
            self.assertEqual(job._reply("read", "claim")["prior_key"], key)
            with patch.object(job, "_request", side_effect=RuntimeError("fresh")):
                with self.assertRaisesRegex(RuntimeError, "fresh"):
                    job._reply("read", "changed")
            atomic(path, dict(response, answer=["wrong"]))
            with self.assertRaises(CheckpointError):
                Ledger(root / "other", "engine", dict(origin, manifest="other"), opts, None,
                       reuse=root)._reply("read", "claim")


class CompactTests(TestCase):
    def setUp(self):
        self.case = case = test_sku_batch.BatchTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.config.update(run_id="low", pipeline=dict(version=VERSION))
        case.create()
        self.answers = dict(
            A=dict(position=["共同目的", ["E7.2"]], points=[
                ["甲", "获得甲", ["E7.2"], [], [], [], [], []],
                ["乙", "使用乙", ["E7.3"], [], [], [], [], []]]),
            B=dict(questions=[["甲？", "", "限制", "甲", "限制下的甲", ["E7.2"], []],
                              ["乙？", "", "", "乙", "乙的程度", ["E7.3"], []]]),
            C=dict(links=dict(R1=["S1"], R2=["S2"]), criteria=dict(R1="限制下的甲", R2="乙的程度"),
                   reasons=[["综合甲乙", "核心", ["S1", "S2"]]]),
            D=dict(checks=dict(position="OK", S1="OK", S2="OK", R1="OK", R2="OK", H1="OK"),
                   reverse=dict(S1=["R1"], S2=["R2"]), support=dict(H1=["S1", "S2"]), main=["H1"], missing=[]))
        self.answers["独"] = dict(checks=dict(H1="OK"))
        self.seen = []

    def fake(self, prompt, config):
        role = prompt[0]
        self.seen.append(role)
        data = json.loads(prompt.split("\n")[-1])
        if role == "B":
            self.assertNotIn("points", data)
        if role == "D":
            self.assertNotIn("links", data)
            self.assertCountEqual(data["H"].values(), [row[0] for row in self.answers["C"]["reasons"]])
        config["_usage"]["total_tokens"] = 3
        return deepcopy(self.answers[role])

    def run_case(self, count):
        with patch("model_api.deepseek", side_effect=self.fake) as mock:
            self.case.batch.execute(self.case.task)
        self.assertEqual(mock.call_count, count)
        return self.case.batch.load("S")

    def test_happy_replay_and_immutable_reuse(self):
        rec, bundle = self.run_case(4)
        self.assertEqual(bundle["state"], "complete")
        self.assertEqual(self.case.inspect()["S"]["metrics"]["usage"]["total_tokens"], 12)
        self.case.config.update(run_id="reuse", reuse_from="low")
        self.case.create()
        rec, result = self.run_case(0)
        self.assertEqual(bundle, result)
        self.assertEqual(self.case.inspect()["S"]["metrics"]["issued"], 0)
        path = next((self.case.batch.out / "S/calls").glob("*.json"))
        atomic(path, dict(read(path), answer={}))
        with self.assertRaises(CheckpointError):
            self.case.inspect()

    def test_repair_reuses_failed_readings_without_inventing_references(self):
        self.answers["B"]["questions"][0][5] = ["E999.9"]
        _, first = self.run_case(3)
        self.assertEqual(first["state"], "review")
        self.case.config.update(run_id="repair", reuse_from="low",
                                pipeline=dict(version=VERSION, schema_repair=True))
        self.case.create()
        self.answers["B"]["questions"][0][5] = ["E7.2"]
        self.seen.clear()
        with patch("model_api.deepseek", side_effect=self.fake) as mock:
            self.case.batch.execute(self.case.task)
        self.assertEqual(self.seen, ["B", "C", "D"])
        prompt = mock.call_args_list[0].args[0]
        self.assertIn("可用编号", prompt)
        self.assertNotIn("E999.9", prompt)
        self.assertEqual(self.case.inspect()["S"]["metrics"]["reused"], 3)

    def test_schema_repair_cannot_force_an_invalid_answer_or_exceed_the_budget(self):
        with self.assertRaises(ValueError):
            validate_policy(dict(version=VERSION, schema_repair="yes"))
        self.answers["C"]["reasons"][0][2] = ["S999"]
        for limit, n in ((4, 4), (10, 5)):
            self.case.config.update(run_id="blocked" + str(limit),
                                    pipeline=dict(version=VERSION, schema_repair=True, limit=limit))
            self.case.create()
            _, data = self.run_case(n)
            self.assertEqual(data["state"], "review")
            self.assertNotIn("reasons", data["groups"])

    def test_missing_role_is_never_inferred_from_the_reference_list(self):
        self.case.config.update(run_id="shape", pipeline=dict(version=VERSION, schema_repair=True))
        self.case.create()
        self.answers["C"]["reasons"] = [["利益", ["S1"]]]
        _, data = self.run_case(5)
        self.assertEqual(data["state"], "review")
        self.assertNotIn("reasons", data["groups"])

    def test_invalid_reverse_is_isolated_and_cannot_confirm_a_link(self):
        self.answers["D"]["reverse"]["S2"] = ["R2", "H1"]
        _, data = self.run_case(4)
        self.assertEqual(data["state"], "partial")
        self.assertIn("reverse/S2", data["unresolved"])
        self.assertEqual(data["groups"]["links"]["value"]["reverse"]["S2"], {})
        self.assertEqual(self.case.inspect()["S"]["unresolved"], 1)

    def test_no_valid_reverse_requires_review(self):
        self.answers["D"]["reverse"] = dict(S1=["R999"], S2=[])
        _, data = self.run_case(5)
        self.assertEqual(data["state"], "review")

    def test_unreviewed_rewrite_cannot_override_a_veto(self):
        self.answers["D"]["checks"]["R1"] = "HOLD 范围过大"
        _, data = self.run_case(4)
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)
        self.assertIn("R1", data["pending"])

    def test_no_disputed_driver(self):
        self.answers["D"]["reverse"]["S2"] = []
        rec, bundle = self.run_case(4)
        self.assertEqual(bundle["state"], "partial")
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)
        bundle["groups"]["links"]["value"]["rows"]["R1"]["edges"]["S1"]["anchors"] = ["E7.3"]
        bundle["result_sha256"] = fingerprint(bundle["groups"])
        with self.assertRaises(ValueError):
            inspect(self.case.batch.material("S")[0], bundle)

    def test_ragged_optional_columns_do_not_guess_new_claims(self):
        points = self.answers["A"]["points"]
        points[0].append([])
        points[1].extend([["E7.3"], ["P.fake"]])
        self.answers["B"]["questions"][0].pop()
        _, data = self.run_case(4)
        self.assertEqual(self.case.inspect()["S"]["points"], 2)
        self.assertEqual(data["groups"]["product"]["withheld_fields"], {"S2": ["optional_layout"]})
        self.assertFalse(data["groups"]["product"]["value"]["bindings"])

    def test_grouped_metadata_preserves_the_same_motive_and_checks_sources(self):
        self.answers["C"]["reasons"] = [["综合甲乙", ["核心", ["S1", "S2"]]]]
        self.run_case(4)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 2)
        self.case.config.update(run_id="badgroup")
        self.case.create()
        self.answers["C"]["reasons"] = [["综合甲乙", ["核心", ["S999"]]]]
        _, bundle = self.run_case(4)
        self.assertEqual(bundle["state"], "review")

    def test_reject_wrong_mandatory_source_despite_valid_optional_column(self):
        self.answers["A"]["points"][0][2] = ["E999.1"]
        self.answers["A"]["points"][0][4] = ["E7.2"]
        _, data = self.run_case(3)
        self.assertEqual(data["state"], "review")
        self.assertNotIn("C", self.seen)

    def test_separate_scope_veto_beats_both_nominations(self):
        self.case.config.update(run_id="guarded", pipeline=dict(version=VERSION, scope_check=True))
        self.case.create()
        self.answers["独"] = dict(checks=dict(S1="OK", S2="OK", R1="OK：依据成立", R2="HOLD 局部不能代表全部", H1="OK"))
        _, result = self.run_case(5)
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)
        self.assertIn("R2", result["pending"])
        self.assertNotIn("R2", result["groups"]["reasons"]["value"]["drivers"])
        self.assertIn("S2", result["groups"]["product"]["value"]["points"])
        with self.assertRaises(ValueError):
            validate_policy(dict(version=VERSION, scope_check=True, limit=4))

    def test_budget_survives_restart(self):
        self.case.config.update(run_id="capped", pipeline=dict(version=VERSION, limit=4))
        self.case.create()
        self.answers["D"]["checks"]["R1"] = "HOLD 范围过大"
        rec, bundle = self.run_case(4)
        self.assertEqual(bundle["state"], "partial")
        self.assertEqual(self.case.inspect()["S"]["metrics"]["issued"], 4)
        (self.case.batch.out / "S/receipt.json").unlink()
        self.run_case(0)
        self.assertEqual(self.case.inspect()["S"]["metrics"]["issued"], 4)

    def test_missing_direction_vote_cannot_be_inferred_from_reverse_links(self):
        del self.answers["D"]["checks"]["R2"]
        _, data = self.run_case(4)
        self.assertEqual(data["state"], "partial")
        self.assertEqual(data["audit"]["review"]["omitted_checks"], ["R2"])
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)
        self.assertNotIn("R2", data["groups"]["reasons"]["value"]["drivers"])

    def test_cannot_drop_an_entire_review_dimension(self):
        for r in ("R1", "R2"):
            del self.answers["D"]["checks"][r]
        _, data = self.run_case(5)
        self.assertEqual(data["state"], "review")

    def test_invalid_and_incomplete(self):
        for n in (3, 11, False):
            with self.assertRaises(ValueError):
                validate_policy(dict(version=VERSION, limit=n))
        del self.answers["D"]["checks"]["S1"]
        _, result = self.run_case(5)
        self.assertEqual(result["state"], "review")
        self.assertNotIn("reasons", result["groups"])

    def test_shared_source_not_enough(self):
        points = dict(S1=dict(basis=["E9.1"]), S2=dict(basis=["E9.2"]))
        dirs = dict(R1=dict(refs=["E9.3"]))
        self.assertFalse(anchors(points, dirs, "R1", "S1"))
        del points["S2"]
        self.assertEqual(anchors(points, dirs, "R1", "S1"), ["E9.1", "E9.3"])
        pages = slices(dict(materials=dict(a="x" * 700, b="y" * 700), parameters={}), 1000)
        self.assertEqual(len(pages), 2)

    def test_explicit_subset_is_sufficient_but_not_superset(self):
        self.answers["C"]["reasons"][0][0] = "综合甲乙"
        self.answers["D"]["support"]["H1"] = ["S1"]
        rec, bundle = self.run_case(4)
        self.assertEqual(bundle["removed_support"], {"H1": ["S2"]})
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)

    def test_transport_and_format_count_against_same_limit(self):
        self.case.config.update(run_id="interrupt", pipeline=dict(version=VERSION, limit=5))
        self.case.create()
        def fail(prompt, config):
            if prompt.startswith("C") and "C" not in self.seen:
                self.seen.append("C")
                raise RuntimeError("service lost")
            return self.fake(prompt, config)
        with patch("model_api.deepseek", side_effect=fail) as mock:
            self.case.batch.execute(self.case.task)
        self.assertEqual(mock.call_count, 5)
        self.assertEqual(self.case.inspect()["S"]["metrics"]["issued"], 5)

    def test_extra_review_evidence_cannot_silently_expand_a_motive(self):
        self.answers["C"]["reasons"][0][2] = ["S1"]
        _, result = self.run_case(5)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)
        self.assertEqual(result["audit"]["scope"]["input"]["H1"]["quotes"].keys(), {"E7.2"})
        self.case.config.update(run_id="reject")
        self.case.create()
        self.answers["独"]["checks"]["H1"] = "HOLD 缺少乙"
        _, result = self.run_case(5)
        self.assertEqual(result["state"], "review")

    def test_extension_requires_a_separate_verified_witness(self):
        self.answers["C"]["reasons"][0][2] = ["S1"]
        self.answers["独"]["checks"]["H1"] = "EXTEND"
        _, bundle = self.run_case(5)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 2)
        bundle["audit"]["scope"]["input"]["H1"]["supplement"]["S2"]["E7.3"] = "编造"
        with self.assertRaises(ValueError):
            inspect(self.case.batch.material("S")[0], bundle)

    def test_extra_nomination_does_not_promote_or_count_as_disagreement(self):
        rows = [dict(text="目的甲", role="核心", points=["S1"]), dict(text="目的乙", role="重要", points=["S2"])]
        keyed = indexed(rows, "H", "text")
        self.assertEqual(keyed, indexed(rows[::-1], "H", "text"))
        self.answers["C"]["reasons"] = [list(row.values()) for row in rows]
        self.answers["B"]["questions"][0][3] = ""
        self.answers["D"]["checks"]["H2"] = "OK"
        self.answers["D"].update(support={k: v["points"] for k, v in keyed.items()}, main=list(keyed))
        _, bundle = self.run_case(4)
        view = bundle["groups"]["reasons"]["view"]
        self.assertFalse(view["disagreements"])
        self.assertEqual(self.case.inspect()["S"]["primary"], ["目的甲"])
        self.assertEqual(list(view["additional"].values()), ["重要"])
        self.assertTrue(view["priority_undetermined"])
        view["additional"].clear()
        bundle["result_sha256"] = fingerprint(bundle["groups"])
        with self.assertRaises(ValueError):
            inspect(self.case.batch.material("S")[0], bundle)

    def evidence_case(self, run, vote="OK"):
        self.case.config.update(run_id=run, pipeline=dict(version=VERSION, scope_check=True, limit=6))
        self.case.create()
        # S1 and S2 share a broad summary. The detail was already extracted from the body.
        self.answers["A"]["points"][1][2] = ["E7.2"]
        self.answers["A"]["points"][1][5] = ["E7.3"]
        self.answers["独"] = dict(checks=dict(S1="OK", S2="OK", R1="OK", R2="OK", H1="OK"))
        self.answers["依"] = dict(votes={"R2/S2": vote, "R2": "OK"})

    def test_unreviewed_subject_cannot_be_restored_by_a_new_anchor(self):
        self.evidence_case("no_subject")
        del self.answers["独"]["checks"]["S2"]
        _, result = self.run_case(6)
        self.assertIn("S2", result["pending"])
        self.assertNotIn("S2", result["groups"]["product"]["value"]["points"])
        self.assertNotIn("R2/S2", result["audit"]["options"])
        self.assertIn("S1", result["groups"]["product"]["value"]["points"])

    def test_short_result_does_not_shift_citations_or_infer_a_concern(self):
        self.answers["B"]["questions"] = [
            ["甲？", "", "限制", "限制下的甲", "E7.2", ""],
            ["乙？", "", "", "乙的程度", "E7.3", ""]]
        _, result = self.run_case(4)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 2)
        for row in result["groups"]["demand"]["value"]["directions"].values():
            self.assertEqual(row["concern"], "")
            self.assertFalse(row["audience"])
            self.assertTrue(row["refs"])

    def test_restore_from_function_without_new_claim(self):
        self.evidence_case("direct")
        _, result = self.run_case(6)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 2)
        reasons = result["groups"]["reasons"]["value"]
        self.assertEqual(reasons["drivers"]["R2"]["anchors"], ["E7.3"])
        self.assertEqual(len(reasons["whole"]), 1)
        self.assertEqual(len(reasons["reasons"]), 2)
        self.assertNotIn("E", self.seen)
        result["audit"]["votes"]["R2/S2"] = "HOLD"
        with self.assertRaises(ValueError):
            inspect(self.case.batch.material("S")[0], result)

    def test_supporting_ref_without_two_readers_does_not_become_a_driver(self):
        self.evidence_case("single")
        self.answers["D"]["reverse"]["S2"] = []
        _, result = self.run_case(6)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)
        self.assertEqual(result["groups"]["links"]["value"]["rows"]["R2"]["supplemental"], {"S2": ["E7.3"]})
        self.assertEqual(result["groups"]["links"]["unpaired"], ["R2"])

    def test_qualified_detail_does_not_override_disputed_edge(self):
        self.evidence_case("detail", "DETAIL")
        _, data = self.run_case(6)
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)
        self.assertIn("R2/S2", data["audit"]["details"])

    def test_title_is_not_an_additional_witness(self):
        self.evidence_case("title")
        self.answers["B"]["questions"][1][5] = ["E7.1"]
        self.answers["A"]["points"][1][5] = ["E7.1"]
        _, bundle = self.run_case(6)
        self.assertFalse(bundle["audit"]["options"])
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)

    def test_missing_or_malformed_vote_is_local(self):
        self.evidence_case("absent", ["OK"])
        _, data = self.run_case(6)
        self.assertTrue(data["audit"]["votes"]["R2/S2"].startswith("HOLD"))
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)

    def test_boundary_veto_overrides_positive_vote(self):
        self.evidence_case("veto")
        self.answers["独"]["checks"]["R2"] = "HOLD 对象改变"
        _, data = self.run_case(5)
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)
        self.assertIn("R2", data["pending"])

    def test_original_purpose_drift_blocks_a_simultaneous_link(self):
        self.evidence_case("drift")
        self.answers["依"]["votes"]["R2"] = "DRIFT"
        _, data = self.run_case(6)
        self.assertEqual(self.case.inspect()["S"]["direct"], 1)
        self.assertIn("R2", data["pending"])
        self.assertEqual(data["audit"]["original_questions"]["R2"]["question"], "乙？")

    def test_budget_exhaustion_keeps_previous_decisions(self):
        self.evidence_case("budget")
        self.case.config.update(run_id="small", pipeline=dict(version=VERSION, scope_check=True, limit=5))
        self.case.create()
        _, data = self.run_case(5)
        self.assertIn("repair_unavailable", data["audit"])
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)

    def test_no_evidence_options_only_requests_known_questions(self):
        self.evidence_case("gaps")
        self.answers["A"]["points"][1][5] = []
        self.answers["依"]["votes"] = {"R2": "OK", "R999/S999": "OK"}
        _, data = self.run_case(6)
        self.assertEqual(data["audit"]["votes"], {})
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)

    def test_unrelated_response_cannot_discard_valid_links(self):
        self.evidence_case("wrong_keys")
        self.answers["依"]["votes"] = {"R999/S999": "OK"}
        _, data = self.run_case(6)
        self.assertIn("repair_unavailable", data["audit"])
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)

    def test_missing_gap_review_cannot_authorize_a_new_link(self):
        self.evidence_case("missing_gap_vote")
        del self.answers["依"]["votes"]["R2"]
        _, data = self.run_case(6)
        self.assertEqual(data["audit"]["votes"]["R2/S2"], "HOLD")
        self.assertEqual(self.case.inspect()["S"]["drivers"], 1)

    def test_existing_driver_gains_approved_evidence_without_losing_its_original(self):
        self.evidence_case("extend")
        self.answers["B"]["questions"][1][5] = ["E7.2", "E7.3"]
        _, data = self.run_case(6)
        self.assertEqual(self.case.inspect()["S"]["drivers"], 2)
        self.assertEqual(data["groups"]["reasons"]["value"]["drivers"]["R2"]["anchors"], ["E7.2", "E7.3"])
        data["audit"]["options"]["R2/S2"]["anchors"] = ["E7.1"]
        with self.assertRaises(ValueError):
            inspect(self.case.batch.material("S")[0], data)

    def test_discrepancies_preserve_sources_without_choosing_a_value(self):
        self.evidence_case("conflict")
        self.answers["依"]["conflicts"] = [["E7.2", "E7.3"], ["E7.3", "E7.2"], ["E7.2", "E8.9"], None]
        _, data = self.run_case(6)
        items = self.case.inspect()["S"]["source_conflicts"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["left"]["ref"], "E7.2")
        self.assertEqual(items[0]["right"]["ref"], "E7.3")
        self.assertEqual(data["groups"]["facts"]["value"]["identity"]["sku"], "S")

    def test_mask_and_missing_source(self):
        sample = dict(materials=dict(E8="maker modelname", E9="plain"))
        result = present(sample, dict(sku="SKU", model="modelname", brand="maker"), 42)
        self.assertNotIn("maker", str(result))
        self.assertIsInstance(result["materials"], list)
        self.assertEqual(sample["materials"]["E8"], "maker modelname")
        self.case.config.update(run_id="withdraw", pipeline=dict(version=VERSION,
                                test_view=dict(omit={"S": ["E7"]}, shuffle_seed=None)))
        self.case.create()
        rec, bundle = self.run_case(0)
        self.assertEqual(bundle["state"], "review")

    def test_valid_but_sparse_reading_rechecks_missing_columns_only(self):
        page = dict(materials={key: dict(kind="selling_point", quotes={key + ".1": key})
                               for key in ["X", "Y", "Z"]}, parameters={})
        class Reader:
            def ask(reader, stage, instruction, data, parse):
                self.assertEqual(set(data["materials"]), {"Y", "Z"})
                return parse(dict(position=["", []], points=reader.answer, questions=[]))
        reader = Reader()
        reader.answer = [["补足", "独立目的", ["Y.1", "Z.1"], [], [], [], [], []]]
        items = [dict(basis=["X.1"])]
        self.assertEqual(len(supplement(reader, "A", 0, page, items)), 2)
        reader.answer = []
        with self.assertRaises(Incomplete):
            supplement(reader, "A", 0, page, items)
        with self.assertRaises(Incomplete):
            supplement(reader, "B", 0, page, [dict(refs=["X.1"])])
