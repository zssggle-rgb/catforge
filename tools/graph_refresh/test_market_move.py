"""Counterexamples use synthetic categories. No database, network, OCR or LLM."""
from copy import deepcopy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.fact_graph.review import hash_of

from .engine import digest
from .impact_source import Case
from .market_move import build
from .move_check import verify
from .move_source import _citations, _moves, _question_items, freeze


def fixture():
    field = dict(code="mobile", name="外出续航", needs=["life"], outcome="外出时能否长时间使用？")
    rule = dict(point="续航", criterion="续航|用时", question="外出.*续航", exclude_point="不支持", codes=["duration"])
    rules = dict(spec_fields=["kind"], capacity_field="size", base_markets=[
        dict(name="small", specs=[["s"]], fields=[]), dict(name="large", specs=[["l"]], fields=[field])],
        broad_values=[], needs={"life": rule}, conditional_point="另购", capacity_gap=.1,
        boundary_gap=.05, price_gap=.25)
    profiles, sales = {}, []
    claim = dict(title="续航", description="外出续航全天", slot=4)
    for i, (sku, brand, category, price) in enumerate([
            ("x", "a", "s", 100), ("old", "b", "s", 99), ("y", "c", "l", 99),
            ("own", "d", "l", 105), ("related", "aa", "l", 101), ("missing", "f", "l", None)]):
        profile = dict(row_id=i + 1, period="A", sku=sku, claims=[deepcopy(claim)],
                       attributes=dict(kind=category, size=10))
        topic = ("large" if category == "l" else "small") + " · 外出续航"
        path = dict(question="外出续航", criterion="用时", point="续航", quote="外出续航全天", codes=["duration"],
                    evidence_id=sku, citations=[dict(excerpt="外出续航全天", ref="E4")])
        profiles[sku] = dict(brand=brand, model=sku, profile=profile, own=sku == "own", in_pool=True, items={},
                             market=topic.split()[0], fields={topic: dict(paths=[path])})
        if price:
            sales.append(dict(model_code=sku, channel="web", period_label="26W51", average_price_cny=str(price),
                              amount_cny=str(price*2), quantity_units="2"))
    for key, name in [("T1", "外出续航"), ("S1", "续航"), ("C1", "用时")]:
        profiles["x"]["items"][key] = dict(sku="x", binding="path", codes=["duration"] if key=="C1" else [],
            detail=dict(id=key, name=name, statement="",
            evidence=[dict(excerpt="外出续航全天", ref="E4")]))
    new = deepcopy(profiles["x"]["profile"])
    new.update(row_id=42, attributes=dict(kind="l", size=10))
    changes = {"x": dict(market="large", profile=new, conflicts=[], impact=dict(field_review=[], evidence_id="m"))}
    policy = dict(channels=["web", "store"], cuts={"small": [], "large": [100]},
                  labels={"small": ["all"], "large": ["low", "high"]})
    edges = [dict(anchor="old", peer="x", channel="web", route="同市场选购"),
             dict(anchor="x", peer="old", channel=None, route="同场景替代"),
             dict(anchor="own", peer="y", channel="web", route="同市场选购")]
    return dict(source=dict(category_code="TEST", project_id="p", period="26W51", event="e"),
                moves=changes, products=profiles, rules=rules, basis=policy, overrides=[], groups=[["a", "aa"]],
                relations=edges, sales=sales)


class MarketMoveTest(unittest.TestCase):
    def checked(self, data):
        original = deepcopy(data)
        result = json.loads(json.dumps(build(data)))
        self.assertEqual(verify(data, result)["status"], "verified_pending_review")
        self.assertEqual(original, data)
        self.assertEqual(build(data), result)
        return result

    def test_nonempty_text_cannot_assign_unrelated_fields(self):
        data = fixture()
        rules = data["rules"]
        fields = rules["base_markets"][1]["fields"]
        fields.append(dict(code="other", name="易清洗", needs=["wash"], outcome="清洗是否方便"))
        rules["needs"] = {n: dict(codes=[c], point=r"\S", criterion=r"\S")
                          for n, c in (("life", "duration"), ("wash", "maintenance"))}
        out = self.checked(data)
        self.assertEqual(out["replacements"]["x"]["members"], ["large · 外出续航"])
        forged = deepcopy(out)
        forged["replacements"]["x"]["members"].append("large · 易清洗")
        with self.assertRaises(ValueError):
            verify(data, forged)
        for key, value in (("binding", "foreign"), ("codes", []), ("codes", ["unmapped"])):
            trial = deepcopy(data)
            trial["products"]["x"]["items"]["C1"][key] = value
            self.assertFalse(self.checked(trial)["replacements"]["x"]["members"])

    def test_current_positioning_requires_bound_evidence(self):
        data = fixture()
        move = data["moves"]["x"]
        item = dict(slot=1, title="外出续航全天")
        move["positioning"] = [item]
        for v in data["products"]["x"]["items"].values():
            v["detail"]["evidence"][0]["ref"] = "E1"
        self.assertTrue(self.checked(data)["replacements"]["x"]["members"])
        item["title"] = "交互"
        self.assertFalse(self.checked(data)["replacements"]["x"]["members"])

    def test_direction_and_totals(self):
        out = self.checked(fixture())
        lists = {r["anchor"]: r["ranked"] for r in out["comparisons"]}
        self.assertEqual(set(lists), {"x", "old", "own", "y"})
        self.assertEqual(lists["old"], [])
        self.assertEqual(lists["x"][0]["peer"], "y")
        self.assertEqual(lists["x"][0]["match"], "相邻带")
        self.assertEqual(lists["x"][0]["current_quotes"], ["large · 外出续航"])
        self.assertEqual(len(out["withdraw"]), 1)
        self.assertEqual(len(out["recheck"]), 1)
        rows = {(r["name"], r["channel"]):r for r in out["after"]}
        self.assertEqual(rows["large｜high", "web"]["units"], "6")
        self.assertIsNone(rows["large", "store"]["units"])
        self.assertIn("missing", rows["large", "web"]["skus"])
        self.assertNotIn("missing", rows["large", "web"]["observed"])

    def test_qualifiers_and_false_positives(self):
        for condition, expected in [("另购", "conditional"), ("不支持", "review"), ("无证", "review"),
                                    ("任务错配", "review"), ("无提及", "unknown")]:
            data = fixture()
            p, move = data["products"]["x"], data["moves"]["x"]
            if condition == "任务错配":
                p["items"]["T1"]["detail"]["name"] = "外出携带"
            elif condition == "无证":
                p["items"]["C1"]["detail"]["evidence"][0]["ref"] = "E1"
            else:
                for row in (p, move):
                    text = row["profile"]["claims"][0]
                    if condition == "无提及":
                        text.update(description="轻便", title="便携")
                    else:
                        text["title"] += condition
            out = self.checked(data)
            self.assertEqual(out["replacements"]["x"]["fields"]["large · 外出续航"]["status"], expected)
            self.assertFalse(out["replacements"]["x"]["members"])
            self.assertTrue(all(r["basis"] == "price_only" for l in out["comparisons"]
                                for r in l["ranked"] if "x" in (l["anchor"], r["peer"])))

    def test_current_citation_and_published_question(self):
        data = fixture()
        p = data["products"]["x"]
        p["items"] = dict(_question_items(p))
        path = p["fields"]["small · 外出续航"]["paths"][0]
        self.assertEqual(list(_citations(p["profile"], path))[0]["ref"], "E4")
        data["products"]["y"]["fields"]["large · 外出续航"]["paths"][0]["citations"] = []
        out = self.checked(data)
        row = next(l for l in out["comparisons"] if l["anchor"] == "x")["ranked"][0]
        self.assertTrue(row["shared"])
        self.assertFalse(row["current_quotes"])

    def test_missing_membership_can_prompt_review_but_never_changes_peer(self):
        data = fixture()
        p = data["products"]["y"]
        p["fields"] = {}
        p["items"] = deepcopy(data["products"]["x"]["items"])
        for item in p["items"].values():
            item["sku"] = "y"
        result = self.checked(data)
        self.assertEqual(set(result["profile_checks"]), {"y"})
        self.assertNotIn("y", result["replacements"])
        row = next(l for l in result["comparisons"] if l["anchor"] == "x")["ranked"][0]
        self.assertEqual(row["basis"], "profile_review")
        self.assertFalse(row["shared"])
        self.assertEqual(row["leads"], ["large · 外出续航"])
        row["shared"] = dict.fromkeys(row["leads"])
        with self.assertRaises(ValueError):
            verify(data, result)

    def test_only_one_parameter_disputed(self):
        data = fixture()
        move = data["moves"]["x"]
        move["conflicts"] = [dict(query=dict(field="rating", slots=[4]))]
        change = self.checked(data)["replacements"]["x"]
        self.assertEqual(change["fields"][change["members"][0]]["paths"][0]["conflicts"], ["rating"])
        data["rules"]["broad_values"] = ["l"]
        data["products"]["y"]["profile"]["attributes"]["size"] = None
        out = self.checked(data)
        self.assertFalse(next(l for l in out["comparisons"] if l["anchor"] == "x")["ranked"])

    def test_tamper(self):
        data = fixture()
        out = build(data)
        for edit in (lambda o: o["comparisons"].pop(), lambda o: o["withdraw"].clear(),
                     lambda o: o["recheck"].clear(), lambda o: o["after"][0].update(amount="99"),
                     lambda o: o["before"][0]["skus"].pop(), lambda o: o.update(review_status="approved"),
                     lambda o: o["replacements"]["x"].update(role="核心"),
                     lambda o: o["replacements"]["x"]["fields"]["large · 外出续航"]["paths"].clear(),
                     lambda o: o["replacements"].update(other={}), lambda o: o.update(extra={})):
            candidate = deepcopy(out)
            edit(candidate)
            with self.assertRaises(ValueError):
                verify(data, candidate)
        for edit in (lambda d: d["sales"].append(d["sales"][0]), lambda d: d["sales"][0].update(period_label="26W50"),
                     lambda d: d["moves"]["x"].update(market="small"),
                     lambda d: d["sales"][0].update(average_price_cny="110")):
            changed = deepcopy(data)
            edit(changed)
            with self.assertRaises(ValueError):
                verify(changed, build(changed))

    def test_read_only_snapshot(self):
        data = fixture()
        p, move = data["products"]["x"], data["moves"]["x"]
        case = Case("x", ["attributes"], p["profile"], dict(p, profile=move["profile"]),
                    "small", "large", [], [], {}, [], {}, False, {})
        impact = dict(move["impact"], action="market_move", slots=[])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def write(name, body):
                path = root / name
                path.write_text(json.dumps(body))
                return digest(path)
            write("site", dict(state=tmp, graph=tmp, markets={"TEST": str(root/"rules")}, overrides={}))
            write("checkpoint.json", {"TEST":dict(input=tmp, event="e")})
            ref = write("rules", data["rules"])
            nodes = write("nodes.jsonl", dict(kind="batch"))
            manifest = dict(output_sha256={"nodes.jsonl":nodes})
            write("manifest.json", manifest)
            domain = dict(battle=hash_of(manifest), segmentation=dict(data["basis"], config_sha256=ref),
                          members=[], ranks=[], reverse_evidence=[])
            pool = dict(profiles={}, supplement=dict(nodes={}))
            roster = []
            for s, product in data["products"].items():
                roster.append(dict(model_code=s, brand_name=product["brand"], model_name=s,
                                   own=product["own"], in_pool=True))
                pool["profiles"][s] = product["profile"]
                domain["members"].append(dict(kind="market", sku=s, name=product["market"]))
            for key, item in p["items"].items():
                pool["supplement"]["nodes"]["profile_item:x:" + key] = item
            ev = dict(domain=domain, pool=pool)
            write("pool.ev", ev)
            approval = write("own-choices.json", dict(edges=data["relations"]))
            metric = write("metric-weekly.json", dict(roster=roster, nodes=[dict(data=r) for r in data["sales"]]))
            write("release.json", dict(metric_weekly_sha256=metric, own_choices_sha256=approval,
                  knowledge=dict(battlefield=dict(package=".", manifest_sha256=hash_of(manifest)))))
            records = [(dict(data["source"], approval=approval), case, impact)]
            active = dict(event="e", summary=dict(supplement_digest=hash_of(ev)))
            with patch("tools.graph_refresh.move_source.inputs_for", return_value=records), \
                    patch("tools.graph_refresh.move_source.current", return_value=active), \
                    patch("tools.graph_refresh.move_source.bundle", return_value=root):
                args = root/"site", root, {}, data["source"], {"TEST":{}}
                self.checked(freeze(*args))
                write("nodes.jsonl", {})
                with self.assertRaises(ValueError):
                    freeze(*args)
            with self.assertRaises(ValueError):
                _moves(records, data["rules"], {"kind":dict(phrases={"l":["wide"], "s":["续航"]},
                                                            question="有哪些规格？")}, ())
