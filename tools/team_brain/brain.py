"""Provision one CatForge GBrain target on its Linux host using installed tools."""

import argparse
import contextlib
import fcntl
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from team_mcp import BrainError, connect_team, verify_page


@dataclass(frozen=True)
class Target:
    name: str
    state_root: str
    gbrain_bin: str
    postgres_image: str
    postgres_port: int
    mcp_port: int
    source: str
    expected_brain_id: str | None = None

    @classmethod
    def load(cls, path):
        raw = json.loads(Path(path).read_text())
        for key in ("state_root", "gbrain_bin", "postgres_image"):
            raw[key] = os.path.expandvars(raw[key])
        for key in ("state_root", "gbrain_bin"):
            p = Path(raw[key]).expanduser()
            if not p.is_absolute() or ".." in p.parts or not re.fullmatch(r"[/a-zA-Z0-9_.-]+", str(p)):
                raise BrainError(f"Expected an absolute, unit-safe path for {key}")
            raw[key] = str(p)
        target = cls(**raw)
        if target.expected_brain_id is not None:
            uuid.UUID(target.expected_brain_id)
        for key in ("name", "source"):
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", getattr(target, key)):
                raise BrainError(f"Invalid {key}")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9./:@_-]+", target.postgres_image):
            raise BrainError("Set postgres_image to a locally installed image")
        ports = (target.postgres_port, target.mcp_port)
        if any(type(p) is not int or not 1024 <= p <= 65535 for p in ports) or ports[0] == ports[1]:
            raise BrainError("Configure two distinct unprivileged ports")
        return target


def run(argv, *, env=None, cwd=None, timeout=120):
    result = subprocess.run(argv, env=env, cwd=cwd, text=True, capture_output=True, timeout=timeout)
    if result.returncode:
        # Native tools may include a DSN or credential handoff in diagnostic output.
        hints = ("permission denied", "address already in use", "connection refused", "not found",
                 "owner_unavailable", "credential_delivery_incomplete", "already exists")
        detail = next((h for h in hints if h in result.stderr.lower()), "inspect target configuration")
        raise BrainError(f"{Path(argv[0]).name} {argv[1]} exited {result.returncode}: {detail}")
    return result.stdout.strip()


def save(path, value):
    """Atomic private file replacement, including the directory entry."""
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(value)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        temp.unlink(missing_ok=True)


def save_json(path, row):
    save(path, json.dumps(row, indent=2, sort_keys=True) + "\n")


def free_port(port):
    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
    except OSError:
        raise BrainError(f"Loopback port {port} is occupied") from None


class Brain:
    def __init__(self, target):
        self.t = target
        self.root = Path(target.state_root)
        self.home = self.root / target.name
        self.journal = self.home / "target.json"
        self.handoff = self.home / "team-writer.json"
        self.name = "cf-brain-" + target.name
        self.volume = self.name + "-pgdata"
        self.unit = Path.home() / ".config/systemd/user" / (self.name + ".service")
        self.endpoint = f"http://127.0.0.1:{target.mcp_port}/mcp"
        self.row = {}

    def native_env(self):
        # Do not inherit another brain's DB, source, credentials or provider settings.
        env = {k: os.environ[k] for k in ("HOME", "LANG", "USER", "XDG_RUNTIME_DIR") if k in os.environ}
        env.update(GBRAIN_HOME=str(self.home), PATH=f"{Path(self.t.gbrain_bin).parent}:/usr/local/bin:/usr/bin:/bin")
        return env

    def native(self, *args, extra=None):
        return run([self.t.gbrain_bin, *args], env={**self.native_env(), **(extra or {})}, cwd=self.home)

    def owned(self, kind, name):
        names = run(["docker", kind, "ls", *(["-a"] if kind == "container" else []),
                     "--format", "{{.Names}}" if kind == "container" else "{{.Name}}"]).splitlines()
        if name not in names:
            return False
        field = ".Config.Labels" if kind == "container" else ".Labels"
        owner = run(["docker", kind, "inspect", "--format",
                     '{{index ' + field + ' "catforge.owner"}}', name])
        if not self.row.get("owner") or owner != self.row["owner"]:
            raise BrainError(f"{kind} {name} belongs to a different target")
        return True

    def preflight(self):
        if not shutil.which("docker") or not os.access(self.t.gbrain_bin, os.X_OK):
            raise BrainError("Install the configured Docker and GBrain runtimes on the target host")
        version = run([self.t.gbrain_bin, "--version"], env=self.native_env(), cwd="/")
        image = run(["docker", "image", "inspect", "--format", "{{.Id}}", self.t.postgres_image])
        run(["systemctl", "--user", "show", "--property=Version", "--value"])
        if self.home.is_symlink() or self.journal.is_symlink():
            raise BrainError("Target directory or registry is a symlink")
        if self.home.exists():
            if not self.journal.is_file():
                raise BrainError("Target directory exists without its ownership record")
            self.row = json.loads(self.journal.read_text())
            if self.row["config"] != self.config_record() or self.row["image_id"] != image:
                raise BrainError("Stored target configuration or image differs")
        if self.t.expected_brain_id and self.t.expected_brain_id != self.row.get("brain_id"):
            raise BrainError("Expected GBrain instance does not match the registry")
        container, volume = self.owned("container", self.name), self.owned("volume", self.volume)
        if self.row.get("brain_id") and not (container and volume):
            raise BrainError("Registered database storage or container is missing")
        if container and not volume:
            raise BrainError("Database volume missing from an existing target")
        if container and self.check_database_binding(image) and self.row.get("brain_id"):
            if self.sql("select brain_id from persistence_brain where singleton=1") != self.row["brain_id"]:
                raise BrainError("Stored and running GBrain instance IDs differ")
        if not container:
            free_port(self.t.postgres_port)
        if self.unit.exists() or self.unit.is_symlink():
            if self.unit.is_symlink() or not self.row or self.unit.read_text() != self.service_text():
                raise BrainError("Service file conflicts with the target ownership record")
        else:
            if run(["systemctl", "--user", "show", self.unit.name, "-p", "FragmentPath", "--value"]):
                raise BrainError("An existing systemd service owns this unit name")
            free_port(self.t.mcp_port)
        return {"target": self.t.name, "source": self.t.source, "gbrain_version": version,
                "image_id": image, "brain_id": self.row.get("brain_id"),
                "action": "reuse" if self.row.get("ready") else "resume" if self.row else "create",
                "container_exists": container, "volume_exists": volume}

    def config_record(self):
        record = asdict(self.t)
        record.pop("expected_brain_id")
        return record

    def check_database_binding(self, image):
        # Limit inspection to the fields needed to prove isolation.
        fields = '["{{.Image}}",{{json .Mounts}},{{json .HostConfig.PortBindings}},{{.State.Running}}]'
        running_image, mounts, ports, running = json.loads(run(["docker", "container", "inspect",
                                                                "--format", fields, self.name]))
        volumes = [m.get("Name") for m in mounts if m["Destination"] == "/var/lib/postgresql/data"]
        expected_ports = {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(self.t.postgres_port)}]}
        if running_image != image or volumes != [self.volume] or ports != expected_ports:
            raise BrainError("Database image, volume or loopback port differs from registry")
        return running

    def service_text(self):
        return (f"# CatForge owner {self.row['owner']}\n[Unit]\nDescription=CatForge {self.t.name}\n"
                f"[Service]\nType=simple\nWorkingDirectory={self.home}\nUMask=0077\n"
                f"ExecStart=/usr/bin/env -i HOME={Path.home()} GBRAIN_HOME={self.home} "
                f"PATH={self.native_env()['PATH']} {self.t.gbrain_bin} serve --http --bind 127.0.0.1 "
                f"--port {self.t.mcp_port} --public-url {self.endpoint.removesuffix('/mcp')} "
                "--surface full --suppress-bootstrap-token\nRestart=on-failure\nRestartSec=3\n"
                "[Install]\nWantedBy=default.target\n")

    def sql(self, query):
        return run(["docker", "exec", self.name, "psql", "-XAt", "-v", "ON_ERROR_STOP=1",
                    "-U", "gbrain", "-d", "gbrain", "-c", query])

    def provision_db(self, plan):
        password = self.home / "pg-password"
        if not password.exists():
            if plan["volume_exists"] or plan["container_exists"]:
                raise BrainError("Database credential is missing for existing storage")
            save(password, secrets.token_urlsafe(40))
        label = "catforge.owner=" + self.row["owner"]
        if not plan["volume_exists"]:
            run(["docker", "volume", "create", "--label", label, self.volume])
        if not plan["container_exists"]:
            run(["docker", "create", "--pull=never", "--name", self.name, "--label", label,
                 "--restart", "unless-stopped", "-p", f"127.0.0.1:{self.t.postgres_port}:5432",
                 "-e", "POSTGRES_USER=gbrain", "-e", "POSTGRES_DB=gbrain",
                 "-e", "POSTGRES_PASSWORD_FILE=/run/secrets/pg-password",
                 "-v", f"{password}:/run/secrets/pg-password:ro",
                 "-v", f"{self.volume}:/var/lib/postgresql/data", self.row["image_id"]])
        run(["docker", "start", self.name])
        for attempt in range(60):
            try:
                with socket.create_connection(("127.0.0.1", self.t.postgres_port), 1):
                    if self.sql("select 1") == "1":
                        break
            except (OSError, BrainError):
                if attempt == 59:
                    raise
                time.sleep(1)
        else:
            raise BrainError("Database did not return its readiness query")
        url = f"postgresql://gbrain:{password.read_text()}@127.0.0.1:{self.t.postgres_port}/gbrain"
        cfg = self.home / ".gbrain/config.json"
        if not cfg.exists():
            if self.row.get("brain_id"):
                raise BrainError("Registered GBrain configuration missing")
            self.native("init", "--non-interactive", "--no-embedding", "--db-only", "--json",
                        extra={"GBRAIN_DATABASE_URL": url})
        if json.loads(cfg.read_text()).get("database_url") != url:
            raise BrainError("GBrain database binding differs from the owned database")
        actual = str(uuid.UUID(self.sql("select brain_id from persistence_brain where singleton=1")))
        if self.row.get("brain_id", actual) != actual:
            raise BrainError("Stored and running GBrain instance IDs differ")
        self.row["brain_id"] = actual
        save_json(self.journal, self.row)

    def grant(self):
        # Names pass the strict identifier allow-list in Target.load.
        source = self.t.source
        if not self.sql(f"select id from sources where id='{source}'"):
            if self.row.get("ready") or source == "default":
                raise BrainError(f"Registered source {source} is missing")
            self.native("sources", "add", source, "--name", source, "--no-federated")
        client = self.name + "-writer"
        existing = self.sql(f"select client_id from oauth_clients where client_name='{client}' and deleted_at is null")
        if self.handoff.exists():
            saved = json.loads(self.handoff.read_text())
            if not existing or saved["client_id"] != existing or saved["source_id"] != source:
                raise BrainError("Existing team handoff does not match the registered client")
        else:
            args = ["--resume", "--client", existing] if existing else []
            self.native("mcp", "grant", client, "--harness", "codex", "--profile", "memory-writer",
                        "--url", self.endpoint, "--source", source, "--credentials-out", str(self.handoff), *args)

    def serve(self):
        if not self.unit.exists():
            self.unit.parent.mkdir(parents=True, exist_ok=True)
            save(self.unit, self.service_text())
        run(["systemctl", "--user", "daemon-reload"])
        run(["systemctl", "--user", "enable", "--now", self.unit.name])
        for _ in range(35):
            try:
                with socket.create_connection(("127.0.0.1", self.t.mcp_port), 1):
                    return
            except OSError:
                time.sleep(1)
        raise BrainError("GBrain MCP listener did not start")

    def ensure(self, plan):
        if not self.row:
            row = {"config": self.config_record(), "image_id": plan["image_id"], "owner": str(uuid.uuid4())}
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                staged = Path(tmp) / "target"
                staged.mkdir(mode=0o700)
                save_json(staged / "target.json", row)
                staged.rename(self.home)
            self.row = row
        self.provision_db(plan)
        self.grant()
        self.serve()
        connect_team(self.endpoint, self.handoff, self.row["brain_id"], self.t.source)
        self.row["ready"] = True
        save_json(self.journal, self.row)
        return {**plan, "brain_id": self.row["brain_id"], "status": "ready"}

    def verify(self):
        if not self.row.get("ready"):
            raise BrainError("Run ensure before verifying this target")
        actual = self.sql("select brain_id from persistence_brain where singleton=1")
        if actual != self.row["brain_id"]:
            raise BrainError("Target identity changed before verification")
        proof = verify_page(self.endpoint, self.handoff, actual, self.t.source, self.row.get("last_proof"))
        save_json(self.home / ("verify-" + proof["marker"] + ".json"), proof)
        self.row["last_proof"] = proof
        save_json(self.journal, self.row)
        return proof

    def execute(self, action):
        if action == "plan":
            return self.preflight()
        if action == "ensure":
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with contextlib.ExitStack() as stack:
            fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
            plan = self.preflight()
            return self.ensure(plan) if action == "ensure" else self.verify()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "ensure", "verify"])
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        result = Brain(Target.load(args.config)).execute(args.action)
        print(json.dumps(result, indent=2))
    except (BrainError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(f"CatForge brain: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
