"""Export a synthetic approved publication, load it back, exercise the same SDK client as the service probe."""

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest

from catforge_gtm.cli import application
from catforge_gtm.release import load_release
from ops import client, export
from test_choices import bundle
from test_release import release, save


def fixture(file):
    bundle(file, ("AX",))
    config = json.loads(file.read_bytes())
    scope = config["scope"]
    root = file.parent
    category = scope["category_code"]
    save(root / "excel-scope.json", {"anchors": ["A", "B"], "candidates": ["X"]})
    digest = hashlib.sha256((root / "excel-scope.json").read_bytes()).hexdigest()
    manifest = export.read(root / "manifest.json")
    item = dict(work=str(root), package=str(root), scope=manifest["scope"], brain_id=scope["instance"])
    index = root / "index.json"
    save(index, dict(status="verified", published=True, coverage_met=True, categories={category: item}))
    proof = export.read(root / "verified.json")
    save(root / (category + "-verify.json"), proof)
    pointers = {proof["current_entry"]: export.read(root / "choice.json"),
                next(iter(manifest["upstream"])): export.read(root / "support.json")}
    plan = dict(index=str(index), category=category, instance=scope["instance"], source=scope["source_id"],
                project=scope["project_id"], scope_sha256=digest, board_receipts=[], evidence=True)
    stage = root / "stage"
    stage.mkdir()
    return plan, stage, pointers


def test_publish_and_client(release, monkeypatch):
    plan, stage, pointers = fixture(release)
    export.export(plan, stage, pointers.__getitem__)
    snapshot = load_release(stage / "release.json")
    app = application(snapshot, "probe")
    monkeypatch.setattr(client, "httpx", SimpleNamespace(
        AsyncClient=lambda **opts: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), **opts)))

    async def run():
        async with app.router.lifespan_context(app):
            result = await client.request("http://127.0.0.1:8765/mcp/gtm", "probe",
                                          {"competitor": "X型-1", "lookup": "model"}, verify=True)
            assert result["structuredContent"]["coverage"]["distinct_hits"] == 1
            assert result["checks"]["invalid_auth"] == 401
            assert result["checks"]["outside_grant"] == "rejected"
            assert result["checks"]["narrowed"]["coverage"]["own_count"] == 1
            assert result["checks"]["unknown_sku"] == "unavailable"
    asyncio.run(run())


@pytest.mark.parametrize("fault", ["scope", "pointer", "source", "occupied"])
def test_failed_export_never_finalizes(release, fault):
    plan, stage, pointers = fixture(release)
    if fault == "scope":
        plan["scope_sha256"] = "0" * 64
    if fault == "source":
        plan["source"] = "other"
    if fault == "occupied":
        save(stage / "existing.json", {})
    calls = []

    def current(slug):
        if fault == "pointer" and slug in calls:
            return dict(pointers[slug], entry="switched")
        calls.append(slug)
        return pointers[slug]

    with pytest.raises(ValueError):
        export.export(plan, stage, current)
    assert not (stage / "release.json").exists()


def test_service_module_binds_loopback_and_runs_client(release):
    bundle(release, ("AX",), ranked=True)
    # Exercise the same module invocation and credential lookup as the installed systemd unit.
    secret = release.parent / "gtm-token"
    secret.write_text("fixture-only\n")
    env = dict(os.environ, CREDENTIALS_DIRECTORY=str(release.parent))
    env.pop("CATFORGE_GTM_TOKEN", None)
    log = release.parent / "service.log"
    with log.open("w") as output:
        proc = subprocess.Popen([sys.executable, "-B", "-s", "-m", "catforge_gtm.cli",
                                 "--release", str(release), "--port", "0"],
                                stderr=output, stdout=output, env=env)
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline and proc.poll() is None:
                address = re.search(r"http://127\.0\.0\.1:(\d+)", log.read_text())
                if address:
                    break
                time.sleep(0.1)
            else:
                pytest.fail("MCP process failed to listen: " + log.read_text())
            result = subprocess.run([sys.executable, "-B", "-I", client.__file__, "X型-1", "--verify",
                                     "--port", address[1]], env=env, check=True, capture_output=True,
                                    text=True, timeout=35)
            payload = json.loads(result.stdout)
            assert payload["server"] == "catforge-gtm"
            assert payload["structuredContent"]["matches"][0]["own"]["sku"] == "A"
            assert payload["checks"]["narrowed"]["rankings"]["coverage"]["own_count"] == 1
        finally:
            proc.terminate()
            proc.wait(timeout=10)
