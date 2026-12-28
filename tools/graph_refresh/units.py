"""Render systemd units on the target host. Installation and enabling are separate."""
from pathlib import Path
import re
import sys

from .sources import read
from tools.metric_graph.sources import require


SCHEDULE = {"routine": "*-*-* 01:00:00"}
ROUTINE_TIMEOUT = "[Service]\nTimeoutStartSec=6h\n"


def render(site, program, config):
    app = Path(site["app"])
    for path in [program, app, config, Path(site["state"]), Path(site["plan"])]:
        require(path.is_absolute() and ".." not in path.parts and re.fullmatch(r"/[a-zA-Z_0-9./-]+", str(path)),
                "Invalid deployment path")
    units = {"catforge-refresh@.service": f"""[Unit]
Description=CatForge graph refresh %i
After=network-online.target postgresql.service
Wants=network-online.target
OnFailure=catforge-refresh-alert@%i.service

[Service]
Type=oneshot
UMask=0077
WorkingDirectory={program}
Environment=PYTHONPATH={program}:{app}/active/app/src:{program}/apps/gtm-mcp/ops
ExecStart={app}/runtime/py/bin/python -B -s -m tools.graph_refresh %i {config}
TimeoutStartSec=100min
Nice=8
IOSchedulingClass=best-effort
IOSchedulingPriority=6
PrivateTmp=yes
ProtectHome=yes
NoNewPrivileges=yes
""", "catforge-refresh-alert@.service": f"""[Unit]
Description=Record CatForge graph refresh failure %i

[Service]
Type=oneshot
UMask=0077
ExecStart=/usr/bin/logger -p daemon.err -t catforge-refresh -- Refresh %i failed. Check the protected journal and recovery marker.
ExecStart=/usr/bin/touch {site['state']}/%i.failed
"""}
    units["catforge-spec-review.service.d/90-base-review.conf"] = (
        f"[Service]\nExecStartPost=/usr/bin/env PYTHONPATH={program}:{app}/active/app/src:{program}/apps/gtm-mcp/ops "
        f"{app}/runtime/py/bin/python -B -P -s -m tools.graph_refresh.base_review {config}\n")
    for name, schedule in SCHEDULE.items():
        units[f"catforge-refresh@{name}.service.d/98-admission.conf"] = ROUTINE_TIMEOUT
        units[f"catforge-refresh-{name}.timer"] = f"""[Unit]
Description=Schedule CatForge {name}

[Timer]
Unit=catforge-refresh@{name}.service
OnCalendar={schedule} Asia/Shanghai
Persistent=yes
AccuracySec=30s

[Install]
WantedBy=timers.target
"""
    return units


if __name__ == "__main__":
    config, program, out = map(Path, sys.argv[1:])
    for name, body in render(read(config), program, config).items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_text(body)
