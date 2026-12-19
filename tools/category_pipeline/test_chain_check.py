"""Offline change and rollback scenarios. Synthetic evidence, no remote or model calls."""

import sys
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import chain_check
import segment_market
import value_induction
from run import fingerprint


def fixture():
    scope = dict(project_id="p", category_code="TEST", version="v")
    data = dict(scope=scope, skus=["a", "b"], roster={}, weekly=[], params={}, docs={},
                config=dict(market=dict(spec_fields=["shape"], price_cuts=[120])),
                needs=dict(questions={}, catalogue={}))
    for sku in ("a", "b", "market-only"):
        data["roster"][sku] = dict(model_code=sku)
        data["params"][sku] = dict(shape="portable")
        data["weekly"].append(dict(model_code=sku, period_label="26W03", channel="shop",
                                   quantity_units="2", amount_cny="200", average_price_cny="100"))
    for sku in data["skus"]:
        question = dict(compare="可关闭提示声")
        links = dict(edges={"S1": dict(role="直接回应", anchors=["E1"])})
        groups = dict(demand=dict(value=dict(directions=dict(R1=question))),
                      links=dict(value=dict(rows=dict(R1=links))),
                      product=dict(value=dict(points=dict(S1=dict(benefit="不干扰休息")))),
                      reasons=dict(value=dict(whole={})))
        data["docs"][sku] = dict(identity=dict(sku=sku, brand=sku.upper()), groups=groups,
                                 source_sha256=fingerprint(groups))
        data["needs"]["questions"][sku + "/R1"] = dict(
            source=deepcopy(question), links=deepcopy(links), whole=[],
            codes=dict(standards=[], tasks=[], concerns=[]))
    axis = fingerprint(["可关闭提示声"])
    signature = fingerprint([axis, "可关闭提示声", ["不干扰休息"]])
    data["values"] = dict(plan=dict(scope=scope, checked=[signature], changes={},
                                    decisions={signature: ["使用时不打扰休息"]},
                                    goals={"使用时不打扰休息": "使用时不打扰休息"},
                                    mapping={axis: ["使用时不打扰休息"]}))
    data.update(replay(data, ("values", "markets", "fields", "peers", "roles")))
    return data


def replay(data, stages):
    """Use real value/market builders. A small deterministic downstream graph exposes stale links."""
    result = {}
    if "values" in stages:
        result["values"] = value_induction.generate(dict(data, value_plan=data["values"]["plan"]), None, 1)
    if "markets" in stages:
        result["markets"] = segment_market.generate(data, None, 1)
    values = result.get("values", data["values"])
    members = result.get("markets", data.get("markets"))["members"]
    fields, peers, roles = {}, {}, {}
    for driver, node in values["drivers"].items():
        skus = node["skus"]
        if len(skus) > 1 and len({members[s]["segment"] for s in skus}) == 1:
            fields["F"] = dict(driver=driver, segment=members[skus[0]]["segment"],
                               members={s: [s + "/R1"] for s in skus})
            peers = {s: [dict(sku=t, fields=["F"]) for t in skus if t != s] for s in skus}
            roles["F"] = dict(state="candidate")
    for stage, rows in (("fields", fields), ("peers", peers), ("roles", roles)):
        result[stage] = {"scope": data["scope"], stage: rows}
    return result


class ChainTests(TestCase):
    def setUp(self):
        self.data = fixture()
        self.dispatch = Mock(side_effect=replay)
        stubs = {"chain_stages": SimpleNamespace(rebuild=self.dispatch)}
        stub = patch.dict(sys.modules, stubs)
        stub.start()
        self.addCleanup(stub.stop)

    def test_affected_stages_reused_branches_and_rollback(self):
        before = deepcopy(self.data)
        ask = Mock(side_effect=AssertionError("unexpected model call"))
        report = chain_check.generate(self.data, ask, 1)
        self.assertEqual(self.data, before)
        self.assertEqual(report["links"]["market_only"], 1)
        for event, reuse in (("weekly", "values"), ("withdraw", "markets")):
            trial = report["trials"][event]
            self.assertEqual(trial["reused"], [reuse])
            self.assertEqual(trial["changes"][reuse]["changed"], 0)
            self.assertEqual(trial["changes"]["fields"]["changed"], 1)
            self.assertEqual(trial["changes"]["peers"]["changed"], 2)
            self.assertEqual(trial["rollback"], report["baseline"])
        self.assertEqual([len(call.args[1]) for call in self.dispatch.call_args_list], [5, 4, 5, 4, 4, 5, 4])
        self.assertEqual(chain_check.verify(report, self.data)["verified_trials"], 2)
        report["trials"]["weekly"]["changes"]["markets"]["changed"] = 999
        with self.assertRaisesRegex(ValueError, "重放证据"):
            chain_check.verify(report, self.data)

    def test_cross_links_checked_even_if_rebuild_agrees(self):
        for path, value in (
            (("fields", "fields", "F", "members", "a"), ["b/R1"]),
            (("peers", "peers", "a", 0, "sku"), "a"),
            (("peers", "peers", "a", 0, "fields"), ["missing"]),
            (("roles", "roles"), {}),
            (("values", "questions", "a/R1", "direct"), {}),
            (("docs", "a", "groups", "links", "value", "rows", "R1"), {}),
        ):
            data = deepcopy(self.data)
            item = data
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                chain_check.generate(data, None, 1)
        self.dispatch.assert_not_called()

    def test_stale_incremental_result_or_rollback_fails(self):
        for fail_forward in (True, False):
            def faulty(data, stages):
                result = replay(data, stages)
                if "values" not in stages and (data["weekly"] != self.data["weekly"]) == fail_forward:
                    result["peers"]["unexpected"] = True
                return result
            self.dispatch.side_effect = faulty
            label = "增量" if fail_forward else "回退"
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label):
                chain_check.generate(self.data, None, 1)

    def test_missing_observations_are_pending(self):
        self.data.update(weekly=[], withdraw=["a/R1", "b/R1"])
        self.data.update(replay(self.data, ("values", "markets", "fields", "peers", "roles")))
        report = chain_check.generate(self.data, None, 1)
        self.assertEqual(chain_check.verify(report, self.data)["pending_trials"], 2)
