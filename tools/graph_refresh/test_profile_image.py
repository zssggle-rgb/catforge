"""No network, database, OCR runtime or language model required."""
import copy
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools.fact_graph.review import hash_of
from . import image_source, profile_image
from .image_check import verify
from .image_questions import contains, questions
from .image_scan import NoRedirect, download, scan
from .test_profile_impact import changed, PROOF
from .profile_impact import assess

RULES = {"mode": {"question": "是否写明节能模式？", "phrases": {"A": ["节能模式"], "B": ["快速模式"]}}}


def fixture(count=1):
    case = changed()
    case.product.update(brand="Test", model="Model")
    case.before["claims"][0]["title"] = "节能模式"
    impact = assess(case)
    query = questions(case, impact, RULES, set())
    photos = [dict(id=i, mpc_id=1, model_code="x", data_period="2026-04", image_type="detail",
                   image_url=f"https://example.org/{i}") for i in range(count)]
    material = dict(id=1, category="C", model_code="x", data_period="2026-04", brand="Test",
                    model_name="Model", pictures=photos)
    return case, impact, material, query


def snapshot(count=1):
    c, i, m, q = fixture(count)
    p = image_source.bind(PROOF, c, i, m, ["C"], q)
    return dict(schema="image-input/v1", batch="one", products=[p])


def page(label="节能模式"):
    return dict(size=[200, 180], preview=False,
                regions=[dict(box=[0, 0, 120, 20], confidence=0.94, text=label)])


def fetch(url, hosts):
    return url.encode()


class ImageTests(unittest.TestCase):
    def test_only_disputed_field(self):
        case, impact, _, query = fixture()
        self.assertEqual(query[0]["slots"], [9])
        self.assertEqual(query[0]["terms"], ["节能模式"])
        for text in ("快速模式", "新鲜感", "节能模式或快速模式"):
            case.after["claims"][0]["title"] = text
            self.assertFalse(questions(case, impact, RULES, []))
        self.assertEqual(questions(case, impact, RULES, ["mode"])[0]["trigger"], "audit_only")
        self.assertFalse(questions(case, dict(impact, action="reuse"), RULES, ["mode"]))
        case.after["claims"][0]["title"] = "节能模式"
        case.before["attributes"]["mode"] = "B"
        self.assertEqual(questions(case, dict(impact, fields={}), RULES, [])[0]["field"], "mode")
        case.after["attributes"]["mode"] = "-"
        self.assertFalse(questions(case, impact, RULES, []))

    def test_identity_is_bound_to_source(self):
        c, i, m, q = fixture()
        for bad in (None, dict(m, brand="Other"), dict(m, model_name="Model-X"), dict(m, category="D"),
                    dict(m, id=2), dict(m, pictures=m["pictures"] * 2),
                    *(dict(m, pictures=[dict(m["pictures"][0], **edit)]) for edit in
                      (dict(model_code="other"), dict(mpc_id=3), dict(data_period="2025-04")))):
            bound = image_source.bind(PROOF, c, i, bad, ["C"], q)
            self.assertEqual((bound["identity"], bound["pictures"]), ("unverified", []))

    @patch.object(image_source, "pg")
    def test_read_only_and_unique(self, pg):
        pg.return_value = b'{"id":1}\n'
        self.assertEqual(image_source.lookup({}, {1}), {1: {"id": 1}})
        self.assertIn("READ ONLY", pg.call_args.args[1])
        self.assertIn("ROLLBACK", pg.call_args.args[1])
        pg.return_value *= 2
        for ids in ({1}, {"1"}):
            with self.assertRaises(ValueError):
                image_source.lookup({}, ids)

    def test_scope_and_control(self):
        c, i, m, _ = fixture()
        inputs = [(PROOF, c, i)]
        with patch.object(image_source, "read", return_value={}), \
                patch.object(image_source, "inputs_for", return_value=inputs), \
                patch.object(image_source, "configuration") as config, \
                patch.object(image_source, "lookup", return_value={1: m}) as db:
            config.return_value.facts = {"category": {"price_labels": ["C"]}}
            args = Path("cfg"), Path("batch"), {}, {"C": RULES}
            self.assertEqual(image_source.freeze(*args)["products"][0]["identity"], "matched")
            db.reset_mock()
            c.after["claims"][0]["title"] = "未提及"
            self.assertFalse(image_source.freeze(*args)["products"])
            db.assert_not_called()
            with self.assertRaises(ValueError):
                image_source.freeze(*args, audit=[["C", "x", "other"]])
            with self.assertRaises(ValueError):
                image_source.freeze(*args, audit=[["C", "x", "mode"]], only_images=[55])

    def test_origin(self):
        for link in ("http://example.org/p", "https://example.org.evil/p", "https://x@example.org/p",
                     "file:///local", None):
            with self.assertRaises(ValueError):
                download(link, ["example.org"])
        with self.assertRaises(ValueError):
            NoRedirect().redirect_request(None)
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(b"bytes")
            self.assertEqual(download("https://example.org/图", ["example.org"]), b"bytes")

    def test_no_interpretation_and_stop(self):
        s = snapshot(8)
        reader = Mock(return_value=page("本款不含节能模式"))
        o = scan(s, ["example.org"], "v1", fetch, reader)
        reader.assert_called_once()
        result = profile_image.build(s, o)
        check = result["products"][0]["checks"][0]
        self.assertEqual(set(check), {"status", "hits", "query"})
        self.assertEqual(check["hits"][0]["region"]["text"], "本款不含节能模式")
        self.assertEqual(verify(s, o, result)["images"], 1)
        reader.reset_mock()
        again = scan(s, ["example.org"], "v1", self.fail, reader, o, s)
        self.assertEqual(o, again)
        reader.assert_not_called()
        with self.assertRaises(ValueError):
            scan(s, ["example.org"], "v1", fetch, reader, o, dict(s, batch="two"))
        scan(s, ["example.org"], "v2", fetch, reader, o, s)
        reader.assert_called_once()

    def test_missing_is_not_negative(self):
        for count, response, state in [(0, [], "unavailable"), (1, [RuntimeError()], "unavailable"),
                                       (1, [dict(page(), regions=[])], "unavailable"),
                                       (6, [page("节能认证")] * 3, "not_seen")]:
            s = snapshot(count)
            o = scan(s, ["example.org"], "v1", fetch, Mock(side_effect=response))
            report = profile_image.build(s, o)
            self.assertEqual(report["products"][0]["checks"][0]["status"], state)
            self.assertEqual(verify(s, o, report)["images"], min(count, 3))

    def test_known_page_first(self):
        s = snapshot(4)
        original = copy.deepcopy(s)
        original["products"][0]["pictures"] = original["products"][0]["pictures"][-1:]
        prior = scan(original, ["example.org"], "v1", fetch, lambda _: page())
        limited = scan(s, ["example.org"], "v1", self.fail, self.fail, prior, original)
        self.assertEqual(limited["order"][0], "3")
        self.assertEqual(verify(s, limited, profile_image.build(s, limited))["images"], 1)

    def test_number_and_table_row(self):
        self.assertFalse(contains("215.3", "15"))
        self.assertFalse(contains("2.5L", "5L"))
        self.assertTrue(contains("１５ Ｌ", "15L"))
        s = snapshot()
        q = s["products"][0]["questions"][0]
        q.update(terms=["150"], headings=["容量(L)"])
        for top, expected in ((0, "found"), (24, "not_seen")):
            content = page("容量（L）")
            content["regions"].append(dict(text="150", confidence=1, box=[130, top, 160, top+20]))
            o = scan(s, ["example.org"], "v1", fetch, lambda data: content)
            report = profile_image.build(s, o)
            verify(s, o, report)
            self.assertEqual(report["products"][0]["checks"][0]["status"], expected)

    def test_tampering(self):
        s = snapshot(2)
        o = scan(s, ["example.org"], "v1", fetch, lambda data: page())
        report = profile_image.build(s, o)
        for edit in (lambda r: r.update(review_status="approved"),
                     lambda r: r["products"].clear(),
                     lambda r: r["products"][0].update(ability=True),
                     lambda r: r["products"][0]["checks"][0]["hits"].clear(),
                     lambda r: r["products"][0]["checks"][0]["hits"][0].update(image_id=1)):
            changed_report = copy.deepcopy(report)
            edit(changed_report)
            with self.assertRaises(ValueError):
                verify(s, o, changed_report)
        for edit in (lambda r: r["files"].pop("1"),
                     lambda r: r["files"]["1"].update(status="read", sha256=r["files"]["0"]["sha256"])):
            bad = copy.deepcopy(o)
            edit(bad)
            with self.assertRaises(ValueError):
                verify(s, bad, dict(report, ocr=hash_of(bad)))

    def test_cli(self):
        s = snapshot()
        o = scan(s, ["example.org"], "v1", fetch, lambda data: page())
        with patch.object(sys, "argv", ["review", "build", "in", "scan"]), \
                patch.object(profile_image, "read", side_effect=[s, o]), \
                patch("sys.stdout", new_callable=io.StringIO) as out:
            profile_image.main()
            self.assertEqual(json.loads(out.getvalue()), profile_image.build(s, o))
