import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[4]
INSTALLER = REPO_ROOT / "scripts/install-xiaoao-openclaw.sh"
AGENT = "xiaoao-home-appliance-market-analyst"
SKILL = "xiaoao-home-appliance-market-analysis"


def test_installer_refreshes_active_openclaw_copies(tmp_path: Path) -> None:
    root = tmp_path / "OpenClaw instance"
    root.mkdir()
    workspace = root / "workspaces" / AGENT
    workspace.mkdir(parents=True)
    agent_dest = workspace / "AGENTS.md"
    agent_dest.write_text("previous agent")

    subprocess.run(["bash", str(INSTALLER), str(root)], cwd=tmp_path, check=True)

    agent_source = REPO_ROOT / "tools/openclaw/agents" / AGENT / "AGENTS.md"
    skill_source = REPO_ROOT / "tools/openclaw/skills" / SKILL / "SKILL.md"
    assert agent_dest.read_bytes() == agent_source.read_bytes()
    for skill_dir in (root / "plugin-skills", root / "workspace/skills", workspace / "skills"):
        assert (skill_dir / SKILL / "SKILL.md").read_bytes() == skill_source.read_bytes()


def test_installer_requires_existing_openclaw_directory(tmp_path: Path) -> None:
    missing = tmp_path / "missing"

    result = subprocess.run(["bash", str(INSTALLER), str(missing)], capture_output=True)

    assert result.returncode == 2
    assert not missing.exists()
