"""Direction changes and missing panel observations must not create false rebuttals."""
import unittest
from check_operating_judgment import audit_series, latest_answers, audit_channel, audit_pair, verify_priorities
from check_operating_judgment import audit_windows, weekly_figures, stable_alternatives, sample_priority
from check_operating_judgment import audit_comparisons, recent_alternatives
from check_operating_judgment import audit_sensitivity, audit_references, verify_link, digest


class TestJudgment(unittest.TestCase):
    def test_only_flag_reversals_for_two_known_references(self):
        ref = dict(byEarly=2, byPrevious=8)
        row = dict(channel="零售", sensitivity=ref, recent=[dict(own=3)])
        board = dict(scope=dict(sku="x"), issues=dict(groups=[dict(sku="x", observations=[row])]))
        title = "末周参照　零售。"
        audit_references(board, {"零售"}, title+"基准敏感　零售。")
        with self.assertRaises(ValueError):
            audit_references(board, {"零售"}, title)
        ref["byEarly"] = None
        audit_references(board, {"零售"}, title)

    def test_independent_references_exclude_subject_and_do_not_impute_missing_weeks(self):
        panel = dict(series={"a": [{"units": n} for n in [1]*6+[4, 3]]},
                     included=["a"], comparable=2, totals=[{"units": 10}]*8)
        values = dict(groupLastPct=25, restLastPct=22.58, omitLastShare=20, byEarly=1, byPrevious=4)
        audit_sensitivity(dict(sensitivity=values), panel, "a", "units")
        with self.assertRaises(ValueError):
            audit_sensitivity(dict(sensitivity=dict(values, restLastPct=25)), panel, "a", "units")
        panel["series"]["a"][5] = None
        audit_sensitivity(dict(sensitivity=dict.fromkeys(values)), panel, "a", "units")

    def test_no_work_requires_a_usable_default_and_matching_blind_input(self):
        f = dict(issue="是否保留原排班", defaultPlan="暂按原计划安排班次", condition=None,
                 yes=None, no=None, relation="none", switchWhen="服务时长有变化时重评")
        h = digest(dict(method="test", phase="audit", scopes={}, decision=f["issue"],
                        defaultPlan=f["defaultPlan"], question=None, branches=[], triggers=[f["switchWhen"]]))
        d = dict(method="test", calls=[dict(input=h)], final=f, plan=f["defaultPlan"], next="无需前置核查",
                 audit=dict(role="none", reason="可执行", note="可执行", flags=[], scope=None, prerequisite=False))
        board = dict(issues=dict(groups=[]))
        raw = dict(reason="可执行", scope=None, usable=True, branches=[], triggers=[True])
        self.assertEqual(verify_link(board, d, raw), [])
        with self.assertRaises(ValueError):
            verify_link(board, d, dict(raw, usable=False))
        with self.assertRaises(ValueError):
            verify_link(board, dict(d, final=dict(f, switchWhen="改判依据变化")), raw)

    def test_compare_same_windows_across_channels_without_forcing_a_winner(self):
        def group(sku, **values):
            return dict(sku=sku, observations=[
                dict(channel=k, id=sku+k, halves=[dict(mix=40),dict(mix=v)]) for k,v in values.items()])
        first = group("a", x=38, y=42)
        second = group("b", x=31, y=35)
        self.assertEqual(recent_alternatives([first,second], "a"), [["bx","by"]])
        for other in [group("b", x=30), group("b", x=33, y=None), group("b", x=37, y=44),
                      group("b", x=38, y=30), group("b", x=41, y=50)]:
            self.assertFalse(recent_alternatives([first,other], "a"))
        self.assertFalse(recent_alternatives([first,second], "unknown"))

    def test_market_bounds_preserve_missing_and_test_largest_possible_reversal(self):
        rows = [{"units": n} for n in [1, 1, 1, 1, 1, 1, 2, 1]]
        panel = dict(series={"x": rows}, included=["x"], comparable=2,
                     channel="a", totals=[{"units": 4}]*8)
        size = dict(channel="a", previous=dict(units=16), current=dict(units=20),
                    growth=dict(matched_skus=2, previous_units=16, current_units=16))
        data = dict(decision_inputs=dict(market="m"), position=dict(places=[
            dict(field=None, market="m", size=size)]))
        item = dict(fixedShare=[25, 31.25], reportedShare=[25, 25], recent=[
            dict(own=2,total=4,share=50,lower=25),dict(own=1,total=4,share=25,lower=12.5)])
        audit_comparisons(item, data, panel, "units", "x")
        with self.assertRaises(ValueError):
            audit_comparisons(dict(item, reportedShare=[25,31.25]), data, panel, "units", "x")
        item["reportedShare"] = None
        for entry in item["recent"]:
            entry["lower"] = None
        audit_comparisons(item, {}, panel, "units", "x")

    def test_compare_alternatives_without_crossing_channels_or_ranking_by_size(self):
        facts = {"a": dict(shift=[-5, 1], delta=-30, channel="x"),
                 "b": dict(shift=[-4, -1], delta=-40, channel="x"),
                 "c": dict(shift=[-8, -3], delta=-60, channel="y"),
                 "d": dict(shift=[-8, 1], delta=-60, channel="x")}
        peers = [{"id": k} for k in facts]
        self.assertEqual(stable_alternatives(facts, "a", peers), ["stronger-stable-alternative:b"])
        self.assertFalse(stable_alternatives(facts, "b", peers))

    def test_weekly_numbers_are_reviewed_separately_from_aggregates(self):
        evidence = {"E": dict(sku="b", kind="period", series=[
            dict(mix=m, gap=None, share=20) for m in (5.21, 13.52, 7.1, 15.37)])}
        self.assertTrue(weekly_figures(evidence, ["13.52% 降到 7.10%"]))
        self.assertFalse(weekly_figures(evidence, ["13.52%", "另有 7.10%"]))
        row = dict(channel="零售", before=dict(peer=5), now=dict(peer=10),
                   halves=[dict(mix=9, gap=0, peer=4), dict(mix=10.5, gap=-8, peer=6)],
                   omitLast=dict(mix=8.34, gap=None), inGroup=False)
        board = dict(products={"b": "乙"}, evidence=evidence,
                     issues=dict(groups=[dict(sku="b", observations=[row])]))
        report = ("零售 · 乙。本款在双款内部占比（%）9→10.5，本款减对照成交均价（元）0→-8。"
                  "去末周后本款内部占比（%）8.34，价差（元）未知。对照不在固定组内。")
        audit_windows(board, ["E", None], report)
        with self.assertRaisesRegex(ValueError, "时段"):
            audit_windows(board, ["E"], report.replace("9→10.5", "13.52→7.1"))

    def test_last_observation_and_denominator(self):
        def sale(n,p):
            return {"units":str(n),"revenue":str(n*p)}
        panel={"series":{"a":[sale(10,20)]*7+[sale(8,15)],
                         "b":[sale(10,10)]*7+[sale(2,10)]},
               "totals":[sale(100,10)]*8}
        row={"sku":"b","text":"w6→w7","series":[
            dict(week="w"+str(k),gap=10,share=10,mix=50) for k in range(4,7)]+[
            dict(week="w7",gap=5,share=8,mix=80)]}
        audit_series(row,panel,"a","units")
        row["text"]=""
        with self.assertRaisesRegex(ValueError,"遗漏"):
            audit_series(row,panel,"a","units")
        panel["series"]["a"][-1]=sale(0,0)
        with self.assertRaisesRegex(ValueError,"补零"):
            audit_series(row,panel,"a","units")
        row["series"][-1].update(gap=None,share=0,mix=0)
        audit_series(row,panel,"a","units")

    def test_read_last_local_repair_only(self):
        rows=[dict(phase="diagnose",answer="{}"),dict(phase="challenge",answer="bad"),
              dict(phase="challenge",answer='```json\n{"test":"E1"}\n```')]
        self.assertEqual(latest_answers(rows),{"diagnose":{},"challenge":{"test":"E1"}})

    def test_independent_denominators(self):
        sales = [{"units": 10, "revenue": 100}] * 8
        panel = {"channel": "online", "included": ["me"], "series": {"me": sales},
                 "totals": sales, "comparable": 2, "members": 4}
        size = {"channel": "online", "previous": {"units": 80}, "current": {"units": 50},
                "growth": {"matched_skus": 2, "previous_units": 40, "current_units": 40}}
        data = {"position": {"places": [{"field": None, "market": "X", "size": size}]},
                "decision_inputs": {"market": "X"}}
        item = dict(own=[40, 40], relative=0, lastWeight=25, coverage=[50, 80])
        audit_channel(item, data, panel, "units", "me")
        decision = dict(selected=dict(action="sample", channel="online"), scope=dict(sku="me", goal="销量"))
        data["decision_inputs"]["panels"] = [panel]
        self.assertFalse(sample_priority(data, decision))
        panel["series"]["me"] = [{"units": 3}] * 4 + [{"units": 4}] * 4
        self.assertTrue(sample_priority(data, decision))
        size["current"]["units"] = 200
        self.assertFalse(sample_priority(data, decision))
        size["current"]["units"] = 50
        panel["series"]["me"] = sales
        with self.assertRaises(ValueError):
            audit_channel(dict(item, coverage=[50, 100]), data, panel, "units", "me")
        size["growth"] = None
        audit_channel(dict(item, coverage=None), data, panel, "units", "me")
        panel["series"]["me"] = [None] * 4 + sales[4:]
        audit_channel(dict(item, coverage=None, own=[None, 40], relative=None), data, panel, "units", "me")

    def test_pair_uses_revenue_and_preserves_no_sales(self):
        def cell(n):
            return dict(own=n*20, peer=n*20, mix=50, gap=-10)
        x = [{"units": 2, "revenue": 20}] * 8
        y = [{"units": 1, "revenue": 20}] * 8
        item = dict(last=cell(1), before=cell(4), now=cell(4), omitLast=cell(3), halves=[cell(2), cell(2)])
        audit_pair(item, x, y, "revenue")
        with self.assertRaises(ValueError):
            audit_pair(dict(item, halves=[cell(2)]), x, y, "revenue")
        item["omitLast"]["gap"] = 10
        with self.assertRaises(ValueError):
            audit_pair(item, x, y, "revenue")

    def test_missing_channel_rejected_even_if_links_deleted(self):
        panel = {"included": [], "comparable": 0, "members": 3}
        board = {"scope": {"sku": "me"}, "issues": {"groups": [], "links": {}}}
        with self.assertRaisesRegex(ValueError, "遗漏问题"):
            verify_priorities(board, {}, {"index": []}, {"online": panel}, "units")
