"""Dry-run contract tests with synthetic, non-appliance examples. No model or database."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import Mock

import change_inputs
import change_order
from tools.graph_refresh import change_plan as plan, change_check, sources
from tools.graph_refresh.material_changes import Record, Document, document, extract
from tools.graph_refresh.candidates import impact
from tools.metric_graph.sources import configuration


GROUPS = {1: "positioning", 5: "selling_point", 8: "selling_point"}
BEFORE = Document("2025-01", 101, {5: ("", "轻装", "无负载连续工作8小时"), 8: ("", "夜间", "20分贝")})
INDEX = dict(source="immutable", limits=["partial"], outgoing=["b"], incoming=["c"], market="m", topics=["t"],
             reasons={"a": dict(refs=["E5.1"], factors=["u"]), "b": dict(refs=["E8.1"], factors=["v"])})
ANSWER = {"共同": [8, 8, "安静"], "主推": False, "新增": [], "缺证": [], "范围": []}


def fixture(after=BEFORE, attributes=None, holds=None):
    r = Record("a", {}, [after], BEFORE, {}, {}, [], [], holds or [], {})
    facts = dict(parameters={}, source_slots={"E5": {"slot": 5}, "E8": {"slot": 8}})
    pair = plan.Pair("a", "current", BEFORE, after)
    r.attributes.update(attributes or {})
    return change_inputs.Context(r, INDEX, facts, [pair], sorted(r.attributes), r.holds,
                                 [[i, "text"] for i in sorted(after.slots)
                                  if BEFORE.slots[i] != after.slots[i]])


def make(ctx, reader=None):
    ds = plan.analyze(ctx.pairs, GROUPS, reader, 1)
    obj = dict(mode="plan_only", comparisons=ds, products={"a": change_inputs.entry(ctx, ds)})
    change_check.verify({"a": ctx}, GROUPS, obj)
    return obj


class Changes(unittest.TestCase):
    @staticmethod
    def packet():
        cfg = configuration("TV")
        row = dict(model_code="x", model_name="model", brand_name="brand", own=False, in_pool=True)
        spec = cfg.facts["inputs"]["sku_selling_points"]
        slots = {col.format(slot=i): "" for g in spec["slot_groups"] for i in g["slots"]
                 for col in spec["slot_columns"].values()}
        period = "2025-01"
        material = dict(slots, id=7, model_code="x", data_period=period, brand="brand", model_name="model",
                        category=cfg.facts["category"]["price_labels"][0], slot1_title="随身", slot4_title="折叠")
        attrs = dict(model_code="x", model_name="model", brand_name="owner", sub_brand_name="brand")
        entries = [dict(source="attributes", row=attrs), dict(source="manufacturer", row=material)]
        old = sources.fingerprints([row], entries)
        material["id"] = 12
        return dict(project_id=cfg.project, category_code="TV", roster=[row], material=entries,
                    inventory={"x": [dict(period=period, id=7, model="model", brand="brand", category=material["category"])]},
                    positions={}, baseline=old, before={"x": dict(period=period, row_id=7, attributes={},
                    claims=[dict(slot=4, tag="", title="折叠", description="")])},
                    control=impact(old, sources.fingerprints([row], entries)))

    def test_renumber_with_only_prior_digest(self):
        packet = self.packet()
        records, groups = extract(packet, ["x"])
        r = records["x"]
        self.assertEqual(r.holds, [])
        self.assertEqual(r.remap, [["2025-01", 7, 12]])
        self.assertEqual(r.prior.slots, r.documents[-1].slots)
        self.assertEqual(groups[4], "selling_point")
        packet["material"][1]["row"]["slot1_title"] = "户外"
        r = extract(packet, ["x"])[0]["x"]
        self.assertIn("missing_prior_position", r.holds)
        self.assertIsNone(r.prior)
        packet["control"] = {}
        with self.assertRaises(ValueError):
            extract(packet, ["x"])

    def test_ambiguous_duplicate_identity_and_loss(self):
        for change, reason in [("duplicate", "ambiguous_records"), ("loss", "source_withdrawn"),
                               ("identity", "identity"), ("period", "period")]:
            data = self.packet()
            cells = data["material"]
            if change == "duplicate":
                cells.append(deepcopy(cells[-1]))
            elif change == "loss":
                cells.pop()
            elif change == "period":
                cells[1]["row"]["data_period"] = "2025-14"
            else:
                cells[1]["row"]["brand"] = "other"
            data["control"] = impact(data["baseline"], sources.fingerprints(data["roster"], cells))
            r = extract(data, ["x"])[0]["x"]
            self.assertIn(reason, r.holds)
            self.assertEqual(change_inputs.entry(change_inputs._context(r, None, None, {}, False),
                                                 {})["status"], "hold")

    def test_first_sighting_and_ineligible_are_distinct(self):
        data = self.packet()
        for k in ("inventory", "before", "baseline"):
            data[k].clear()
        data["control"] = {"x": ["entered"]}
        r = extract(data, ["x"])[0]["x"]
        for excluded, expected in ((False, "new"), (True, "hold")):
            ctx = change_inputs._context(r, None, None, {}, excluded)
            entry = change_inputs.entry(ctx, {})
            self.assertEqual(entry["status"], expected)
            change_check.verify({"x": ctx}, GROUPS, dict(mode="plan_only", products={"x": entry}, comparisons={}))

    def test_identity_and_empty(self):
        cfg = configuration("TV")
        sql = sources.profile_sql(cfg, include_dates=True)
        self.assertIn("READ ONLY", sql)
        self.assertIn('"slot1_tag"', sql)
        self.assertIn('"online_week"', sql)
        row = dict(model_code="x", model_name="m", brand_name="b", own=True, in_pool=False)
        item = dict(source="manufacturer", row=dict(model_code="x", id=8, data_period="2025-02",
                                                   slot1_title="色彩", slot4_title="移动"))
        old = sources.fingerprints([row], [item], business=True)
        orig = sources.fingerprints([row], [item])
        item["row"].update(id=45, updated_at="later")
        self.assertEqual(old, sources.fingerprints([row], [item], business=True))
        self.assertNotEqual(orig, sources.fingerprints([row], [item]))
        item["row"]["slot1_title"] = "售后"
        self.assertNotEqual(old, sources.fingerprints([row], [item], business=True))
        cell = dict(slot=7, title="-", description=None, tag="")
        self.assertFalse(document("2025-01", 2, [cell]).slots)
        with self.assertRaises(ValueError):
            document("2025-01", 2, [dict(cell, title="Z")] * 2)

    def test_reimport_and_unit_alias_do_not_need_model(self):
        spy = Mock(side_effect=AssertionError)
        for data in [BEFORE.slots, {**BEFORE.slots, 8: ("", "夜间", "20 dB")}]:
            ctx = fixture(Document("2025-01", 102, data))
            entry = make(ctx, spy)["products"]["a"]
            self.assertEqual(entry["status"], "reuse")
            self.assertEqual(entry["scope"]["tasks"], ["provenance"])
        spy.assert_not_called()

    def test_shifted_lead_does_not_mean_changed_benefit(self):
        after = Document("2025-01", 102, {5: BEFORE.slots[8], 8: BEFORE.slots[5]})
        item = make(fixture(after))["products"]["a"]
        self.assertEqual(item["status"], "local_review")
        self.assertEqual(item["scope"]["directions"], [["out", "b"], ["in", "c"]])
        self.assertNotIn("drivers", item["scope"]["tasks"])

    def test_changed_condition_without_changed_number(self):
        ctx = fixture(Document("2025-03", 102, {**BEFORE.slots, 5: ("", "轻装", "满负载工作8小时")}))
        spy = Mock(return_value=ANSWER)
        obj = make(ctx, spy)
        change = next(iter(obj["comparisons"].values()))
        self.assertEqual(change["quantities"]["8小时"]["review"], "check_scope")
        self.assertEqual(obj["products"]["a"]["scope"]["reasons"], ["a"])
        self.assertEqual(obj["products"]["a"]["scope"]["factors"], ["u"])
        self.assertEqual(plan.analyze(ctx.pairs, GROUPS, spy, 1, obj["comparisons"]), obj["comparisons"])
        spy.assert_called_once()
        for section, field, value in [("products", "status", "reuse"), ("products", "limits", []),
                                      ("comparisons", "review_old", []), ("comparisons", "quantities", {}),
                                      ("comparisons", "actions", [])]:
            edited = deepcopy(obj)
            next(iter(edited[section].values()))[field] = value
            with self.assertRaises(ValueError):
                change_check.verify({"a": ctx}, GROUPS, edited)

    def test_new_value_evidence_and_unsupported_leads(self):
        ctx = fixture(Document("2025-02", 102, {**BEFORE.slots, 5: ("", "野外", "可离线求救")}))
        good = dict(ANSWER, 新增=[[5, "离线求救", "无信号可求助"]])
        item = make(ctx, Mock(return_value=good))["products"]["a"]
        self.assertIn("drivers", item["scope"]["tasks"])
        self.assertEqual(item["scope"]["topics"], ["t"])
        self.assertNotIn("five_groups", item["scope"]["tasks"])
        bad = dict(good, 新增=[[5, "未提及", "推测"]])
        for result in (bad, [], None, {}, dict(good, 范围=[[20, 30, "错指"]])):
            item = make(ctx, Mock(return_value=result))["products"]["a"]
            self.assertEqual(item["status"], "hold")
        self.assertEqual(make(ctx, Mock(side_effect=TimeoutError))["products"]["a"]["status"], "hold")

    def test_unrelated_work_excluded(self):
        for key, task in [("online_week", "emergence"), ("power", "configuration")]:
            obj = make(fixture(attributes={key: "0"}))["products"]["a"]
            self.assertIn(task, obj["scope"]["tasks"])
            self.assertNotIn("profile_links", obj["scope"]["tasks"])
        self.assertEqual(plan.routes([], feeds=["missing"]), ["review"])
        self.assertNotIn("official_price", plan.routes([], feeds=["channel"]))
        self.assertNotIn("channel_price", plan.routes([], feeds=["official"]))
        self.assertIn("roles", plan.routes([], feeds=["weekly"]))
        self.assertEqual(plan.routes(["new_sku"]), ["five_groups"])
        self.assertEqual(make(fixture(holds=["conflict"]))["products"]["a"]["status"], "hold")

    def test_later_reasons_cannot_be_used_in_history(self):
        broken = plan.Pair("a", "history", BEFORE, Document("2025-03", 104, BEFORE.slots), ("later",))
        row = plan.decide(broken, GROUPS)
        with self.assertRaises(ValueError):
            change_check._verify_pair(broken, row, GROUPS, {})

    def test_gate(self):
        cfg = dict(action=change_order.ACTION, run_id="x", program_sha256=change_order.program_hash(),
                   commit="rev", model="stub", workers=1, limit=1, skus=["a"], raw={}, accepted={})
        order = change_order._order(cfg, "pin")
        self.assertEqual(order["stage"], "pilot")
        with self.assertRaises(ValueError):
            change_order._order(dict(cfg, program_sha256="drift"), "pin")
        with self.assertRaises(ValueError):
            change_order._order(dict(cfg, workers=0), "pin")
        self.assertEqual(change_order._pilot(cfg, order, Path(".")), {})
        self.assertEqual(change_order._cache(cfg, Path(".")), {})

    def test_claim_split_or_folded_into_another_slot(self):
        after = Document("2025-02", 150, {5: ("", "续航", "工作模式与速度可调整"),
                                          8: ("", "轻装低噪", "无负载连续工作且保持安静")})
        ctx = fixture(after)
        answer = dict(ANSWER, 缺证=[[5, "无负载连续工作8小时", "持续运行"]])
        report = make(ctx, Mock(return_value=answer))
        decision = next(iter(report["comparisons"].values()))
        item, = decision["counterevidence"]
        self.assertEqual(item["evidence"][0]["slot"], 8)
        self.assertEqual(item["screening"], "possible_overlap")
        self.assertEqual(decision["quantities"]["8小时"]["review"], "old_only")
        item["evidence"].clear()
        with self.assertRaises(ValueError):
            change_check.verify({"a": ctx}, GROUPS, report)
