import dataclasses
import json
import socket
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from brain import Brain, BrainError, Target, free_port, run, save_json
from team_mcp import TeamClient, check_page, post, verify_page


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

    def test_shared_plan_uses_only_dedicated_database(self):
        self.assertNotIn("shared_cluster", self.brain.config_record())
        config = dict(self.brain.config_record(), shared_cluster=self.id)
        config.pop("postgres_image")
        save_json(self.cfg, config)
        b = Brain(Target.load(self.cfg))
        b.unit = self.brain.unit
        credential = b.root / "cluster-credentials" / b.t.name
        credential.parent.mkdir(parents=True)
        credential.write_text("p?#")
        credential.chmod(0o644)
        with self.assertRaises(BrainError):
            b.shared_password()
        credential.chmod(0o600)
        self.assertIn("p%3F%23@", b.shared_url())
        identity = ["cf_unit_test", "cf_unit_test", f"catforge:{self.id}:unit-test", 16, True, True]
        with patch("brain.shutil.which", return_value="psql"), patch("brain.free_port"), patch(
                "brain.run", side_effect=["v1", "", json.dumps(identity), "f", ""]) as runner:
            self.assertEqual(b.preflight()["action"], "create")
            for call in runner.call_args_list:
                self.assertNotIn("docker", call.args[0])
                self.assertNotIn("p?#", str(call.args))
        for index, wrong in enumerate(["cf_tv", "postgres", "wrong", 15, False, False]):
            bad = identity.copy()
            bad[index] = wrong
            with patch.object(b, "sql", return_value=json.dumps(bad)), self.assertRaises(BrainError):
                b.check_shared()
        with patch.object(b, "sql", side_effect=[json.dumps(identity), "t"]), self.assertRaises(BrainError):
            b.check_shared()
        with patch.object(b, "check_shared"), patch.object(b, "bind_database") as bind:
            b.provision_db({})
            bind.assert_called_once_with(b.shared_url())

    def test_native_errors_do_not_expose_secrets(self):
        with self.assertRaisesRegex(BrainError, "exited 3") as err:
            run(["sh", "-c", "echo private-example >&2; exit 3"])
        self.assertNotIn("private-example", str(err.exception))

    def test_ownership_is_required(self):
        with patch("brain.run", side_effect=[self.brain.name, "foreign"]):
            with self.assertRaisesRegex(BrainError, "different target"):
                self.brain.owned("container", self.brain.name)

    def mock_preflight(self):
        self.enterContext(patch("brain.run", side_effect=lambda a, **k: "image" if "image" in a else ""))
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
        row = {"config": self.brain.config_record(), "image_id": "other"}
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
        self.enterContext(patch("brain.connect_team"))
        self.enterContext(patch.object(self.brain, "check_database_binding", return_value=False))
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

    def test_existing_database_real_binding_and_expected_id(self):
        binding = ["image", [{"Destination": "/var/lib/postgresql/data", "Name": self.brain.volume}],
                   {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.t.postgres_port)}]}, True]
        with patch("brain.run", return_value=json.dumps(binding)):
            self.brain.check_database_binding("image")
            with self.assertRaisesRegex(BrainError, "volume or loopback"):
                self.brain.check_database_binding("foreign")
        self.mock_preflight()
        self.brain.t = dataclasses.replace(self.t, expected_brain_id=self.id)
        with self.assertRaisesRegex(BrainError, "Expected GBrain"):
            self.brain.preflight()

    def test_database_init_once_and_grant_resume(self):
        self.brain.home.mkdir(parents=True)
        self.brain.row = {"owner": "unique", "image_id": "image"}
        def native(*args, extra=None):
            if args[0] == "init":
                cfg = self.brain.home / ".gbrain/config.json"
                cfg.parent.mkdir()
                save_json(cfg, {"database_url": extra["GBRAIN_DATABASE_URL"]})
        native_mock = self.enterContext(patch.object(self.brain, "native", side_effect=native))
        self.enterContext(patch("brain.run"))
        self.enterContext(patch("brain.socket.create_connection"))
        with patch.object(self.brain, "sql", side_effect=["1", self.id, "1", self.id]):
            self.brain.provision_db({"container_exists": False, "volume_exists": False})
            self.brain.provision_db({"container_exists": True, "volume_exists": True})
        self.assertEqual(native_mock.call_count, 1)
        with patch.object(self.brain, "sql", side_effect=["default", "existing-client"]):
            self.brain.grant()
        self.assertIn("--resume", native_mock.call_args.args)
        (self.brain.home / "pg-password").unlink()
        with self.assertRaisesRegex(BrainError, "credential"):
            self.brain.provision_db({"container_exists": True, "volume_exists": True})

    def test_service_and_receipt(self):
        self.brain.home.mkdir(parents=True)
        self.brain.row = {"owner": "unique", "ready": True, "brain_id": self.id}
        with patch("brain.run"), patch("brain.socket.create_connection"):
            self.brain.serve()
            self.assertEqual(self.brain.unit.read_text(), self.brain.service_text())
        with patch.object(self.brain, "sql", return_value=self.id), patch("brain.verify_page", return_value={"marker": "test"}):
            self.brain.verify()
        self.assertEqual(json.loads((self.brain.home / "verify-test.json").read_text()), {"marker": "test"})
        self.assertEqual(json.loads(self.brain.journal.read_text())["last_proof"]["marker"], "test")

    def test_busy_port(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            with self.assertRaisesRegex(BrainError, "occupied"):
                free_port(sock.getsockname()[1])

    def test_http_formats_and_mcp_errors(self):
        response = MagicMock()
        response.read.return_value = b'data: {"ok":true}\n\n'
        response.headers.get_content_type.return_value = "text/event-stream"
        with patch("team_mcp.request.build_opener") as factory:
            factory.return_value.open.return_value.__enter__.return_value = response
            self.assertEqual(post("http://localhost/", b"{}", {}), {"ok": True})
        client = TeamClient.__new__(TeamClient)
        client.endpoint, client.headers = "http://localhost/mcp", {}
        with patch("team_mcp.post", return_value={"result": {"content": [{"text": "{}"}]}}):
            self.assertEqual(client.call("whoami"), {})
        with patch("team_mcp.post", return_value={"error": {"code": -1}}):
            with self.assertRaises(BrainError):
                client.call("whoami")

    @patch("team_mcp.time.sleep")
    @patch("team_mcp.request.build_opener")
    def test_explicit_rate_limit_retries_same_payload(self, factory, sleep):
        endpoint = "http://localhost/mcp"
        busy = HTTPError(endpoint, 429, "busy", {"Retry-After": "3"}, None)
        stream = MagicMock()
        stream.__enter__.return_value.read.return_value = b'{"ok":true}'
        send = factory.return_value.open
        send.side_effect = [busy, stream]
        self.assertEqual(post(endpoint, b"{}", {}), {"ok": True})
        sleep.assert_called_once_with(3)
        self.assertEqual(send.call_args_list[0], send.call_args_list[1])

    @patch("team_mcp.time.sleep")
    @patch("team_mcp.request.build_opener")
    def test_other_error_or_long_delay_does_not_replay(self, factory, sleep):
        endpoint = "http://localhost/mcp"
        for code, delay in [(429, "3600"), (403, "1"), (503, "2")]:
            with self.subTest(code=code):
                factory.return_value.open.side_effect = HTTPError(endpoint, code, "error", {"Retry-After": delay}, None)
                with self.assertRaisesRegex(BrainError, f"status {code}"):
                    post(endpoint, b"{}", {})
        sleep.assert_not_called()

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
