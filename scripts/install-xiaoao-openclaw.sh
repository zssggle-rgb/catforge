#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || ! -d "$1" ]]; then
  printf 'Usage: %s <existing OpenClaw directory>\n' "$0" >&2
  exit 2
fi

repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
openclaw_root=$(cd -- "$1" && pwd -P)
agent_name=xiaoao-home-appliance-market-analyst
skill_name=xiaoao-home-appliance-market-analysis
agent_source="$repo_root/tools/openclaw/agents/$agent_name/AGENTS.md"
skill_source="$repo_root/tools/openclaw/skills/$skill_name/SKILL.md"
workspace="$openclaw_root/workspaces/$agent_name"

if [[ ! -f "$agent_source" || ! -f "$skill_source" ]]; then
  printf 'Missing XiaoAo agent or skill source in %s\n' "$repo_root" >&2
  exit 2
fi

for skill_dir in "$openclaw_root/plugin-skills" "$openclaw_root/workspace/skills" "$workspace/skills"; do
  mkdir -p -- "$skill_dir/$skill_name"
  install -m 0644 -- "$skill_source" "$skill_dir/$skill_name/SKILL.md"
done
install -m 0644 -- "$agent_source" "$workspace/AGENTS.md"
