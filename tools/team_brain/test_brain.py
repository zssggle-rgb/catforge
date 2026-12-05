import dataclasses
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from brain import Brain, BrainError, Target, run, save_json
from team_mcp import TeamClient, check_page, verify_page


class BrainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.t = Target("unit-test", str(self.path / "registry"), "/usr/bin/true", "pg:v16",
                        25331, 25332, "default")
        self.brain = Brain(self.t)
        self.brain.unit = self.path / "unit.service"
        self.cfg = self.path / "config.json"
        self.id = "cb65c9eb-a1fd-4d17-97bf-c0cfebca296a"

    def test_config_and_private_replacement(self):
        save_json(self.cfg, dataclasses.asdict(self.t))
        self.assertEqual(self.t, Target.load(self.cfg))
        self.assertEqual(self.cfg.stat().st_mode & 0o777, 0o600)
        for field, value in (("name", "../old"), ("source", "a'"), ("gbrain_bin", "/x/../y"),
                             ("postgres_image", "${UNSET}"), ("postgres_port", self.t.mcp_port)):
            save_json(self.cfg, {**dataclasses.asdict(self.t), field: value})
            with self.subTest(field=field), self.assertRaises(BrainError):
                Target.load(self.cfg)

    def test_native_errors_do_not_expose_secrets(self):
        with self.assertRaisesRegex(BrainError, "exited 3") as err:
            run(["sh", "-c", "echo private-example >&2; exit 3"])
        self.assertNotIn("private-example", str(err.exception))

    def test_ownership_is_required(self):
        with patch("brain.run", side_effect=[self.brain.name, "foreign"]):
            with self.assertRaisesRegex(BrainError, "different target"):
                self.brain.owned("container", self.brain.name)

    def mock_preflight(self):
        self.enterContext(patch("brain.run", side_effect=lambda a, **k: "image" if "image" in a else "ok"))
        self.enterContext(patch("brain.shutil.which", return_value="/bin/docker"))
        self.enterContext(patch("brain.free_port"))
        self.enterContext(patch.object(self.brain, "owned", return_value=False))

    def test_plan_readonly_and_unowned_collision(self):
        self.mock_preflight()
        self.assertEqual(self.brain.execute("plan")["action"], "create")
        self.assertFalse(self.brain.root.exists())
        self.brain.home.mkdir(parents=True)
        with self.assertRaisesRegex(BrainError, "ownership record"):
            self.brain.execute("ensure")

    def test_drift_and_missing_storage_refused(self):
        self.mock_preflight()
        self.brain.home.mkdir(parents=True)
        row = {"config": dataclasses.asdict(self.t), "image_id": "other"}
        save_json(self.brain.journal, row)
        with self.assertRaisesRegex(BrainError, "differs"):
            self.brain.preflight()
        save_json(self.brain.journal, {**row, "image_id": "image", "brain_id": self.id})
        with self.assertRaisesRegex(BrainError, "missing"):
            self.brain.preflight()

    def test_interrupted_provision_reuses_owner_then_repeats(self):
        self.mock_preflight()
        grant = self.enterContext(patch.object(self.brain, "grant", side_effect=[BrainError("offline"), None, None]))
        self.enterContext(patch.object(self.brain, "serve"))
        self.enterContext(patch.object(self.brain, "provision_db"))
        def persist_brain(*_):
            self.brain.row["brain_id"] = self.id
        self.brain.provision_db.side_effect = persist_brain
        with self.assertRaisesRegex(BrainError, "offline"):
            self.brain.execute("ensure")
        owner = json.loads(self.brain.journal.read_text())["owner"]
        self.assertEqual(self.brain.execute("ensure")["action"], "resume")
        with patch.object(self.brain, "owned", return_value=True):
            self.assertEqual(self.brain.execute("ensure")["action"], "reuse")
        self.assertEqual(owner, self.brain.row["owner"])
        self.assertEqual(grant.call_count, 3)

    def test_verify_id_before_write(self):
        self.brain.row = {"ready": True, "brain_id": self.id}
        with patch.object(self.brain, "sql", return_value="other"), patch("brain.verify_page") as write:
            with self.assertRaisesRegex(BrainError, "identity"):
                self.brain.verify()
            write.assert_not_called()

    def test_source_bound_grant_and_private_handoff(self):
        self.brain.home.mkdir(parents=True)
        save_json(self.brain.handoff, {"client_id": "client-a", "source_id": "default"})
        with patch.object(self.brain, "sql", side_effect=["default", "different"]):
            with self.assertRaisesRegex(BrainError, "handoff"):
                self.brain.grant()
        with patch.object(self.brain, "sql", side_effect=["default", "client-a"]):
            self.brain.grant()
        self.assertNotIn("GBRAIN_DATABASE_URL", self.brain.native_env())

    def test_generated_service_private_and_scoped(self):
        self.brain.row = {"owner": "owner"}
        unit = self.brain.service_text()
        self.assertIn("--bind 127.0.0.1", unit)
        self.assertIn("GBRAIN_HOME=" + str(self.brain.home), unit)
        self.assertNotIn("postgresql://", unit)

    def test_readback_fresh_client_and_complete_body(self):
        save_json(self.cfg, {"client_id": "team"})
        content = {}
        def call(name, **args):
            if name == "put_page":
                content["compiled_truth"] = args["content"].split("---\n\n")[1]
                content.update(slug=args["slug"], source_id="default")
            return content
        with patch("team_mcp.TeamClient") as factory:
            factory.return_value.call.side_effect = call
            proof = verify_page("endpoint", self.cfg, self.id, "default")
            self.assertEqual(factory.call_count, 2)
            self.assertEqual(factory.return_value.check_identity.call_count, 2)
        with self.assertRaises(BrainError):
            check_page({**content, "compiled_truth": "extra\n" + content["compiled_truth"]}, proof)

    def test_oauth_binding(self):
        with self.assertRaisesRegex(BrainError, "endpoint"):
            TeamClient("one", {"mcp_url": "two"})
        with patch("team_mcp.post", return_value={"access_token": "example"}):
            client = TeamClient("http://localhost/mcp", {"mcp_url": "http://localhost/mcp",
                                "client_secret": "example", "client_id": "example"})
        who = {"transport": "oauth", "client_id": "team", "source_id": "default",
               "profile": "memory-writer", "scopes": ["read", "write"]}
        with patch.object(client, "call", side_effect=[who, {"brain_id": self.id}]):
            client.check_identity(self.id, "default", "team")
        with patch.object(client, "call", side_effect=[who, {"brain_id": "other"}]):
            with self.assertRaises(BrainError):
                client.check_identity(self.id, "default", "team")


if __name__ == "__main__":
    unittest.main()
