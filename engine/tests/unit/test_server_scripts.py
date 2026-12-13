"""The server shell scripts parse, and recover.sh only calls server.sh commands that exist."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = [
    ROOT / "scripts/server.sh",
    ROOT / "infra/vps/provision.sh",
    ROOT / "infra/vps/backup.sh",
    ROOT / "infra/vps/recover.sh",
    ROOT / "infra/vps/backup-check-timer.sh",
]


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_script_parses(script: Path) -> None:
    subprocess.run(["bash", "-n", str(script)], check=True)  # noqa: S603, S607


def test_recover_uses_existing_server_commands() -> None:
    recover = (ROOT / "infra/vps/recover.sh").read_text()
    server = (ROOT / "scripts/server.sh").read_text()
    used = set(re.findall(r"scripts/server\.sh ([a-z-]+)", recover))
    assert {"prepare-db", "up"} <= used
    for cmd in used:
        assert re.search(rf"^  {cmd}\)", server, re.M), cmd


def test_backup_carries_what_recover_restores() -> None:
    backup = (ROOT / "infra/vps/backup.sh").read_text()
    recover = (ROOT / "infra/vps/recover.sh").read_text()
    for name in ("delta.dump", "mattermost.dump", "mattermost-config.json", "app.env"):
        assert name in backup and name in recover, name


def test_weekly_backup_check_is_installed_and_runs_a_root_owned_copy() -> None:
    timer = (ROOT / "infra/vps/backup-check-timer.sh").read_text()
    assert "ExecStart=/usr/local/sbin/tradearena-backup-check --check --notify" in timer
    assert "OnCalendar=Sun" in timer
    assert "backup-check-timer.sh" in (ROOT / "infra/vps/provision.sh").read_text()
    recover = (ROOT / "infra/vps/recover.sh").read_text()
    assert "backup-check-timer.sh" in recover
    assert "send backup.ok" in recover and "send backup.failed" in recover
