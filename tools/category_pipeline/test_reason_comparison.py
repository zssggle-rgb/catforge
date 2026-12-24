"""Deterministic, category-independent tests. No model connection."""
from copy import deepcopy
from decimal import Decimal
import unittest

import reason_order as job
import reason_comparison as build
import reason_check as check
import reason_challenge as review
import reason_priority as priority


def sample():
    docs, products, members, nodes, main = {}, {}, {}, {}, {}
    for i, s in enumerate("abcz"):
        slots = {"x": dict(kind="selling_point", evidence_id=s), "z": dict(kind="audience_text", evidence_id=s)}
        facts = {"source_slots": slots}
        whole = dict(h=dict(role="核心", text="长时续航轻松携带", sources=["r", "other"]),
                     f=dict(role="辅助", text="任意地点", sources=["r"]))
        text = ["便携，长时续航20h", "长时续航20h", "续航更强", "unknown"][i]
        docs[s] = dict(groups=dict(reasons=dict(value=dict(whole=whole)), facts=dict(value=facts)),
                       passages={"r": ("x", text), "other": ("z", "长时续航")})
        products[s] = dict(passages={k: dict(slot=v[0], text=v[1], evidence_id=s)
                                    for k, v in docs[s]["passages"].items()},
                           fields={}, conflicts=[], source_sha256=s, reasons={
                           k: dict(v, refs=v["sources"]) for k, v in whole.items()})
        nodes[s] = dict(brand="ABAA"[i], own=i != 1)
        members[s] = dict(segment=["m", "m", "n", None][i], spec="form", capacity_band=0)
        main[s] = []
    main["a"] = [dict(sku="b", rank=1)]
    graph = dict(products=products, benefits=dict(catalogue={}), pairs={s: {} for s in docs})
    graph["pairs"]["a"]["b"] = dict(rank=1, axes={})
    return dict(graph=graph, docs=docs, nodes=nodes, main=main, scope={}, pin={}, members=members,
                market=dict(price_cuts=[10], capacity_cuts=[20]),
                cells={s: {("i", "one"): Decimal(12), ("ii", "one"): Decimal(15)} for s in docs})


def model(stage, question, batch):
    if stage == "reason_reverse":
        return dict(checks=[[i, "部分支持", "部"] for i, *_ in batch])
    return dict(rows=[[i, "部", "续航", "续航", "携带另核"] for i, *_ in batch])


class TestReason(unittest.TestCase):
    def test_prior_relation_alone_does_not_count_as_a_review(self):
        data = self.pool()
        data["graph"]["products"]["a"]["fields"]["f"]["paths"] = {"v": {"reasons": ["h"]}}
        for pair in data["graph"]["pairs"]["a"].values():
            pair["axes"]["f"]["both"] = ["v"]
        graph, votes, stats = job.build(data, ["a"], model, 1)
        self.assertEqual(stats["main_checked"], 2)
        self.assertEqual(stats["sent_coverage"], 2)
        ledger = graph["products"]["a"]["dispatch"]
        self.assertEqual(ledger["waves"][0][0], ["h", "b", "coverage"])
        ledger["waves"][0][0][-1] = "partial"
        with self.assertRaises(ValueError):
            check.verify(graph, data, ["a"], votes)

    @staticmethod
    def pool():
        data = sample()
        data["main"]["a"].append(dict(sku="c", rank=2))
        data["graph"]["pairs"]["a"]["c"] = dict(axes={})
        data["graph"]["products"]["a"]["fields"] = {"f": dict(active=["h"])}
        for pair in data["graph"]["pairs"]["a"].values():
            pair["axes"]["f"] = dict(both=[])
        data["graph"]["benefits"].update(products={"a": dict(fields={"f": dict(paths={})})},
                                          pairs={"a": {"b": {}, "c": {}}})
        return data

    def test_main_before_numeric_echo_and_one_replacement(self):
        d = self.pool()
        # A different route with no matching number participates in the same field.
        d["graph"]["products"]["c"]["fields"] = {"f": dict(active=["other"])}
        g, votes, stats = job.build(d, ["a"], model, 1)
        trace = g["products"]["a"]["dispatch"]
        self.assertEqual(trace["waves"], [[["h", "c", "weak"]]])
        self.assertEqual(stats["sent_gap"], 1)
        self.assertEqual(stats["supported_gap"], 1)
        rejected = {("a", "h", "c")}, []
        out, _, counters = job.build(d, ["a"], model, 1, baseline=rejected)
        self.assertEqual(counters["sent_retry"], 1)
        rec = out["products"]["a"]["reasons"]["h"]["trials"]
        self.assertEqual((rec["c"]["business"], rec["b"]["business"]), ("判读无效", "收窄"))
        done, _, _ = job.build(d, ["a"], model, 1, baseline=({("a", "h", "c")}, votes))
        self.assertFalse(done["products"]["a"]["dispatch"]["waves"])

    def test_failed_read_falls_back_only_once(self):
        d = self.pool()
        g, votes, counts = job.build(d, ["a"], lambda *_: {}, 6)
        self.assertFalse(votes)
        self.assertEqual(counts["sent_retry"], 1)
        self.assertEqual(len(g["products"]["a"]["dispatch"]["waves"]), 2)
        for mutate in ("state", "kind", "repeat", "guard", "risk"):
            obj = deepcopy(g)
            product = obj["products"]["a"]
            ledger = product["dispatch"]
            if mutate == "state":
                product["reasons"]["h"]["trials"]["b"]["business"] = "保留"
            elif mutate == "kind":
                ledger["waves"][-1][0][-1] = "first"
            elif mutate == "repeat":
                ledger["waves"].append(ledger["waves"][-1])
            elif mutate == "guard":
                ledger["guards"].append(["h", "c", "同", "x"])
            else:
                product["counterexamples"]["c"] = ["h", "f"]
            with self.assertRaises(ValueError):
                check.verify(obj, d, ["a"], votes)

    def test_same_material_not_retried(self):
        d = self.pool()
        d["graph"]["products"]["c"]["passages"]["r"]["text"] = "长时续航20h"
        d["docs"]["c"]["passages"]["r"] = ("x", "长时续航20h")
        g, _, counts = job.build(d, ["a"], lambda *_: {}, 4)
        self.assertNotIn("sent_retry", counts)
        self.assertEqual(counts["status_未排入"], 1)

    def test_cross_reason_leads_are_by_opponent_and_advice_can_only_narrow(self):
        d = sample()
        g, votes, _ = job.build(d, ["a"], model, 1)
        product = g["products"]["a"]
        row = product["reasons"]["h"]
        product["reasons"]["second"] = deepcopy(row)
        self.assertEqual(priority.risks(product), {"b": ["h", "second"]})
        self.assertEqual(len(priority.guard_queue({"a": product}, votes)), 1)
        trace = dict(inherited=[["a", "h", "b"]], waves=[], guards=[["a", "h", "b", "异", "x"]])
        priority.annotate({"a": product}, trace)
        self.assertEqual(row["trials"]["b"]["business"], "待核")
        self.assertEqual(row["trials"]["b"]["review"]["action"], "收窄")
        trace["guards"][0][3] = "同"
        priority.annotate({"a": product}, trace)
        self.assertEqual(row["trials"]["b"]["business"], "收窄")

    def test_rotation_and_history(self):
        d = sample()
        order = priority.rotate(d, [("a", "h", "c"), ("a", "j", "c"), ("b", "h", "a")])
        self.assertEqual(order[-1][1], "j")
        self.assertEqual(job.history(None, d, None), (set(), []))
        with self.assertRaises(ValueError):
            job.approved({"pilot": {}}, {"stage": "full"}, None, d)

    def test_literal_typography_and_shared_quote(self):
        ids = [["u"], ["v"], ["屏幕可旋转180度"]]
        row = [1, "部", "旋转180°", "角度", "速度"]
        self.assertIsNone(review.verdict(row, ids, legacy=True))
        self.assertEqual(review.verdict(row, ids)["excerpt"], "旋转180度")
        self.assertIsNone(review.original_phrase("旋转180°", ["旋转180度", "旋转１８０度"]))
        self.assertIsNone(review.verdict([1, "部", "旋转90°", "角度", "速度"], ids))
        d = sample()
        product = d["graph"]["products"]["a"]
        fact = dict(role="核心", text="持续供电", sources=["v"])
        product["passages"]["v"] = dict(slot="x", text="持续供电20h", evidence_id="a")
        product["reasons"]["second"] = dict(fact, refs=["v"])
        d["docs"]["a"]["groups"]["reasons"]["value"]["whole"]["second"] = fact
        d["docs"]["a"]["passages"]["v"] = ("x", "持续供电20h")
        g, votes, counts = job.build(d, ["a"], model, 1)
        self.assertEqual(counts["shared_excerpt"], 2)
        g["products"]["a"]["reasons"]["h"]["trials"]["b"]["business"] = "收窄"
        with self.assertRaises(ValueError):
            check.verify(g, d, ["a"], votes)

    def test_calendar(self):
        periods = dict(recent=["one"], channels=["online"])
        row = dict(model_code="s", period_label="one", channel="online", amount_cny=12, quantity_units=3)
        rows = [dict(row, amount_cny=v) for v in (None, "NaN", -1, 0)]
        rows += [dict(row, period_label="two"), dict(row, channel="other"), row]
        self.assertEqual(build.calendar(rows, periods, ["s"]), {"s": {("one", "online"): Decimal(4)}})
        with self.assertRaises(ValueError):
            build.calendar([row, row], periods, ["s"])

    def test_scope_and_boundaries(self):
        d = sample()
        self.assertEqual(set(build.pool(d, "a")), {"b", "c"})
        self.assertEqual(check.opponents(d, "a"), build.pool(d, "a"))
        self.assertFalse(build.pool(d, "a")["c"]["rank"])
        for value in (9, 10, 11):
            d["cells"]["c"]["i", "one"] = Decimal(value)
            self.assertEqual("c" in build.pool(d, "a"), value >= 10)
        d["cells"]["c"] = {("i", "one"): Decimal(12), ("i", "two"): Decimal(11)}
        self.assertNotIn("c", build.pool(d, "a"))
        d["members"]["a"]["segment"] = None
        self.assertNotIn("z", build.pool(d, "a"))

    def test_missing_and_ambiguous(self):
        d = sample()
        index = build.evidence(d)
        self.assertNotIn("other", index["a"])
        self.assertEqual(list(build.Retrieval(index).find(["a"], ["未知"])), [("a", [])])
        ids = [["x"], ["r"], ["长期续航"]]
        for row in (None, {}, [1], [1, "同", "快速", "A", ""], [1, "部", "续航", "A", ""],
                    [1, "同", True, "A", ""], [1, "部", "续航", "独有", "B"]):
            self.assertIsNone(review.verdict(row, ids))
        with self.assertRaises(ValueError):
            job.approved({}, dict(stage="full"), None, {})

    def test_audit_and_attacks(self):
        d = sample()
        graph, votes, stats = job.build(d, ["a", "b"], model, 2)
        self.assertGreater(stats["收窄"], 0)
        self.assertEqual(stats["main"], 1)
        for edit in ("rank", "alias", "missing", "unsupported", "borrowed", "invented", "silent"):
            copy = deepcopy(graph)
            product = copy["products"]["a"]
            row = product["reasons"]["h"]
            if edit == "rank":
                product["pool"]["c"]["rank"] = 2
            elif edit == "alias":
                row["refs"].append("other")
            elif edit == "missing":
                row["trials"].pop("c")
            elif edit == "unsupported":
                row["trials"]["b"]["review"]["action"] = "保留"
            elif edit == "invented":
                row["trials"]["b"]["prior"] = ["other"]
            elif edit == "silent":
                del row["trials"]["b"]["echoes"]
            else:
                row["trials"]["b"]["challenge"] = ["other"]
            with self.assertRaises(ValueError):
                check.verify(copy, d, ["a", "b"], votes)

    def test_reorder_seed_and_failure(self):
        data = sample()
        graph, votes, _ = job.build(data, ["a", "b"], model, 1)
        self.assertEqual(job.build(data, ["b", "a"], model, 1)[0], graph)
        second, _, _ = job.build(data, list("abcz"), model, 1, graph["products"], votes)
        self.assertEqual(second["products"]["a"], graph["products"]["a"])
        for bad in (lambda *_: None, lambda *_: {"rows": [[], "x"]},
                    lambda *args: {"rows": model(*args)["rows"] * 2}):
            report, answers, _ = job.build(data, ["a"], bad, 1)
            self.assertEqual(answers, [])
            self.assertNotIn("review", report["products"]["a"]["reasons"]["h"]["trials"]["b"])

    def test_alternate_and_conflict(self):
        data = sample()
        data["graph"]["products"]["b"]["conflicts"] = ["measurement"]
        def identical(stage, question, batch):
            if stage == "reason_reverse":
                return dict(checks=[[i, "续航", "同"] for i, *_ in batch])
            return dict(rows=[[i, "同", "续航", "长时续航", ""] for i, *_ in batch])
        graph, _, _ = job.build(data, ["a"], identical, 1)
        trial = graph["products"]["a"]["reasons"]["h"]["trials"]["b"]
        self.assertEqual(trial["review"]["right"], ["r"])
        self.assertEqual(trial["review"]["excerpt"], "续航")
        self.assertEqual(trial["review"]["action"], "收窄")
        self.assertEqual(review.cues("面积1.25平方米")[1], review.cues("1.25㎡")[1])

    def test_unverified_description_is_not_a_claim(self):
        data = sample()
        def inflated(stage, question, batch):
            return dict(rows=[[i, "同", "长时续航", "长时续航随时随地充电", "使用条件"] for i, *_ in batch])
        graph, _, _ = job.build(data, ["a"], inflated, 1)
        result = graph["products"]["a"]["reasons"]["h"]["trials"]["b"]
        self.assertNotIn("随时随地", str(result))
        self.assertEqual(result["review"]["action"], "待核")
        self.assertEqual(result["review"]["excerpt"], "长时续航")
        self.assertTrue(any("20h" in z for _, _, z in result["echoes"]))

    def test_opposite_reading_is_held(self):
        def opposite(stage, question, batch):
            if stage == "reason_reverse":
                return dict(checks=[[i, "目标不同", "异"] for i, *_ in batch])
            return model(stage, question, batch)
        graph, _, stats = job.build(sample(), ["a"], opposite, 1)
        self.assertEqual(stats["待核"], stats["read"])
        self.assertEqual(graph["products"]["a"]["reasons"]["h"]["trials"]["b"]["review"]["action"], "待核")
