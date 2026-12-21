"""Synthetic non-appliance sample. Registration, turnover and promotion are independent."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import role_emerging as build
import role_emerging_check as check
import role_emerging_order as job
from run import fingerprint
from test_role_facts import register


def fixture(stop=8, snapshot="i", extra=""):
    nodes, rows = {}, []
    for s in "abcdef" + extra:
        starts = {"a": 1, "b": 2, "c": 3, "d": 5, "e": 6, "f": 7, "g": 9, "h": 11}
        week = starts[s]
        week_id = f"25W{week:02}"
        fields, cards, std = {}, {}, {}
        if s != "c":
            grade = "option" if s in "ab" else "lead"
            route = dict(basis="standard", standards=["r"], reasons=["h"])
            fields["q"] = dict(level=grade, active=["h"], paths={"p": route})
            cards["p"] = dict(standards=["r"], claim_leads=[])
            std["r"] = dict(refs=["i"])
        cards["z"] = dict(standards=[], claim_leads=["o"])
        nodes[s] = dict(identity=dict(model="model"+s, brand=s), source_sha256="original"+s,
                        market=dict(spec="portable", price_band=0, capacity_band=None),
                        parameters=dict(start=dict(raw=week_id, evidence_id=s), x=dict(raw="yes", evidence_id=s)),
                        fields=fields, position=dict(refs=["o"]), unassigned=dict(reasons=[]), cards=cards,
                        conflicts=[], standards=std, reasons={"h": dict(role="核心")})
        for t in range(week, stop+1):
            rows.append(dict(model_code=s, channel="online", period_label=f"25W{t:02}",
                             quantity_units="1", amount_cny="150" if s=="a" and t<=4 else "40"))
    return dict(scope=dict(category_code="portable", project_id="p", fact_snapshot=snapshot),
                basis=dict(profiles=nodes, topics={"q": dict(name="outdoors", signals=[["x", "yes"]])},
                           catalogue={"p": "battery life", "z": "repairability"}),
                weekly=rows, market=dict(periods=[f"25W{i:02}" for i in range(1, stop+1)], price_cuts=[100],
                                         recent_weeks=4, channels=["online"], spec_fields=["type"]),
                policy=dict(windows=[2, 4, 8], week_field="start", unverified=[]), pins={}, previous=None)


def result(data):
    keys = list(data["basis"]["profiles"])
    graph = job.build(data, keys)
    check.verify(graph, data, keys)
    return graph


def only(graph):
    return next(iter(graph["groups"].values()))


def track(graph, *k):
    return only(graph)["tracks"][fingerprint(k)]


class SupplyTests(TestCase):
    def test_denominators_and_migration(self):
        data = fixture()
        graph = result(data)
        group = only(graph)
        self.assertEqual(group["cohorts"]["early"], list("abc"))
        self.assertEqual(track(graph, "lead", "q")["observation"]["status"], "candidate")
        self.assertEqual(track(graph, "lead", "q")["observation"]["earlier_alternatives"], ["a", "b"])
        self.assertEqual(track(graph, "lookup", "z")["observation"]["status"], "context")
        self.assertEqual(track(graph, "config", "q", "x", "yes")["observation"]["status"], "context")
        view = build.compare(group, 4, 0, ["path", "q", "p"], ["local", "p"])
        self.assertEqual(view["moved_in"], ["a"])
        self.assertEqual(view["unseen_before"], ["d", "e", "f"])
        self.assertEqual(view["after"]["market_units"], 21)
        self.assertNotIn("8", group["windows"])
        data["weekly"].reverse()
        self.assertEqual(graph, job.build(data, list("fedcba")))

    def test_review_and_recall(self):
        data = fixture()
        data["basis"]["scope"] = data["scope"]
        for n in data["basis"]["profiles"].values():
            n["sources"] = {"orig": dict(kind="positioning", description="previous", evidence_id="old")}
        graph = result(data)
        label = next(iter(graph["groups"]))
        view = build.inspect_candidate(graph, data["basis"], label, ["lead","q"])
        self.assertEqual(sorted(view["earlier_positioning"]), ["a","b"])
        self.assertIn("check_earlier_positioning", view["checks"]["warnings"])
        self.assertEqual(build.market_view(only(graph), 0, ["local","p"])["assessment"], "verify_entry")
        view["checks"]["decision"] = "confirmed"
        with self.assertRaises(ValueError):
            check.verify(graph,data,list("abcdef"))

    def test_unknown_conflict_and_concentration(self):
        data = fixture()
        p = data["basis"]["profiles"]
        p["a"]["parameters"]["start"]["raw"] = "1994年99周"
        p["b"]["conflicts"] = [{"field":"x"}]
        p["e"]["identity"]["brand"] = p["f"]["identity"]["brand"] = "d"
        p["c"]["market"]["spec"] = None
        graph = result(data)
        self.assertEqual(graph["unplaced"], ["c"])
        self.assertEqual(only(graph)["cohorts"]["unknown"], ["a"])
        self.assertNotIn("b", track(graph, "config", "q", "x", "yes")["refs"])
        self.assertEqual(track(graph, "lead", "q")["observation"]["status"], "watch")
        self.assertEqual(build.date_key("2025年02周"), build.date_key("25W02"))

    def test_one_missing_record_reverses_growth(self):
        data = fixture()
        data["basis"]["scope"] = data["scope"]
        for s in ("b", "c"):
            del data["basis"]["profiles"][s]["parameters"]["start"]
        for node in data["basis"]["profiles"].values():
            node["sources"] = {}
        graph = result(data)
        label = next(iter(graph["groups"]))
        view = build.inspect_candidate(graph, data["basis"], label, ["lead", "q"])
        self.assertEqual(view["decision"], "watch")
        self.assertIn("single_record_sensitive", view["checks"]["warnings"])
        self.assertEqual(view["observation"]["late"], list("def"))
        only(graph)["checks"].clear()
        with self.assertRaises(ValueError):
            build.inspect_candidate(graph, data["basis"], label, ["lead", "q"])

    def test_duplicate_gaps_and_order(self):
        data = fixture()
        data["weekly"].append(data["weekly"][0])
        with self.assertRaises(ValueError):
            result(data)
        data["weekly"].pop()
        data["weekly"] = [x for x in data["weekly"] if x["period_label"] != "25W03"]
        data["market"]["periods"].remove("25W03")
        graph = result(data)
        self.assertIsNone(graph["rules"]["split"])
        self.assertNotIn("4", only(graph)["windows"])
        self.assertEqual(track(graph,"lead","q")["observation"]["status"],"insufficient")

    def test_independent_tamper(self):
        data = fixture()
        base = result(data)
        for change in [lambda x: track(x,"lead","q")["observation"].update(status="confirmed"),
                       lambda x: track(x,"local","p")["history"].update(streak=3),
                       lambda x: only(x)["items"]["c"].update(first="25W02"),
                       lambda x: only(x)["surges"]["4"].clear(),
                       lambda x: track(x,"lead","q")["refs"].pop("d"),
                       lambda x: only(x)["windows"]["4"][1]["a"].pop()]:
            graph = deepcopy(base)
            change(graph)
            with self.assertRaises(ValueError):
                check.verify(graph,data,list("abcdef"))

    def test_replay_and_new_generations(self):
        first = result(fixture())
        second = fixture(10, "ii", "g")
        second["previous"] = first
        two = result(second)
        self.assertEqual(track(two, "lead", "q")["history"]["added"], ["g"])
        self.assertEqual(track(two, "lead", "q")["history"]["streak"], 1)
        third = fixture(12, "iii", "gh")
        third["previous"] = two
        three = result(third)
        self.assertEqual(track(three,"lead","q")["history"]["state"], "supply_expansion")
        third["previous"] = three
        self.assertEqual(track(result(third),"lead","q")["history"]["state"], "same_material")
        third["scope"]["project_id"] = "other"
        with self.assertRaises(ValueError):
            result(third)

    def test_changed_material_and_withdrawal(self):
        data = fixture(10,"ii")
        data["previous"] = result(fixture())
        n = data["basis"]["profiles"]["b"]
        n["fields"]["q"]["level"] = "lead"
        n["source_sha256"] = "revised"
        data["basis"]["profiles"]["f"]["fields"].clear()
        graph = result(data)
        h = track(graph,"lead","q")["history"]
        self.assertEqual([h["changed_material"],h["removed"],h["streak"]],[["b"],["f"],0])
        data["basis"]["topics"]["q"]["name"]="different"
        self.assertEqual(track(result(data),"lead","q")["history"]["state"], "incomparable")

    def test_acceptance_gate(self):
        data = fixture()
        with TemporaryDirectory() as tmp, patch.object(job, "inputs", return_value=data), patch.object(
                job, "submit", side_effect=register):
            root = Path(tmp)
            cfg = dict(action=job.ACTION, program_sha256=job.program_hash(), run_id="pilot", skus=["a","b"],
                       policy=data["policy"], commit="test")
            path = root / "plan.json"
            job.execute(path, job.seal(path,cfg),None,root)
            manifest = root / "emerging/pilot/manifest.json"
            cfg.update(skus=list("abcdef"),run_id="full")
            plan = root / "full.json"
            with self.assertRaises(ValueError):
                job.execute(plan,job.seal(plan,cfg),None,root)
            review = root / "review.json"
            obj = dict(decision="pass",reviewer="independent",checks=dict.fromkeys(job.CHECKS, True),
                       manifest=str(manifest),sha256=job.digest(manifest))
            cfg["pilot"] = dict(path=str(review),sha256=job.seal(review,obj))
            final = root / "approved.json"
            job.execute(final,job.seal(final,cfg),None,root)
            self.assertEqual(job.read(root / "emerging/full/manifest.json")["model_calls"],0)
