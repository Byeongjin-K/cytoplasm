"""Release stop switches preserve units and data and are reversible."""
from pathlib import Path

import pytest

from automation import legacy_services as services


@pytest.mark.parametrize("name", ["report-hub", "hermes-dashboard"])
def test_switch_requires_exact_off(tmp_path: Path, name: str):
    assert services.release_mode(tmp_path, name) == "on"
    flag = tmp_path / ".hermes/release-flags" / f"{name}-off"
    flag.parent.mkdir(parents=True)
    flag.write_bytes(b"off")
    assert services.release_mode(tmp_path, name) == "off"
    flag.write_bytes(b"off\n")
    with pytest.raises(ValueError):
        services.release_mode(tmp_path, name)


@pytest.mark.parametrize("name", ["report-hub", "hermes-dashboard"])
def test_stop_and_restore_verify_units_without_deleting_data(tmp_path, name):
    run = _Systemd(services.UNITS[name])
    database = tmp_path / ".hermes/kanban.db"
    database.parent.mkdir()
    database.write_bytes(b"board-data")

    assert services.install(tmp_path, name, "off", run) == 0
    assert services.released_off(tmp_path, name)
    assert services.check(tmp_path, name, "off", run) == "ok"
    assert services.check(tmp_path, name, "on", run) == "stale"
    assert services.install(tmp_path, name, "on", run) == 0
    assert not services.released_off(tmp_path, name)
    assert all(run.active.values()) and all(run.enabled.values())
    assert database.read_bytes() == b"board-data"
    assert not any("remove" in call or "mask" in call for call in run.calls)


def test_failed_stop_does_not_claim_expected_shutdown(tmp_path):
    assert services.install(tmp_path, "report-hub", "off", lambda _argv: (1, "")) != 0
    assert not services.released_off(tmp_path, "report-hub")


def test_off_marker_does_not_hide_running_unit(tmp_path):
    marker = services.marker_path(tmp_path, "report-hub")
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"off")
    assert services.check(tmp_path, "report-hub", "off", lambda _argv: (0, "active")) == "stale"


def test_cli_stops_checks_and_restores_with_local_systemctl_fake(tmp_path):
    import os
    import subprocess
    import sys

    binary = tmp_path / "bin"
    binary.mkdir()
    systemctl = binary / "systemctl"
    systemctl.write_text(
        '#!/bin/bash\ncase "$2" in\n'
        'disable) printf inactive > "$STATE"; printf disabled > "$STATE.enabled";;\n'
        'enable) printf active > "$STATE"; printf enabled > "$STATE.enabled";;\n'
        'is-active) value="$(< "$STATE")"; printf "%s\\n" "$value"; [[ "$value" == active ]] || exit 3;;\n'
        'is-enabled) value="$(< "$STATE.enabled")"; printf "%s\\n" "$value"; [[ "$value" == enabled ]] || exit 1;;\n'
        '*) exit 99;; esac\n'
    )
    systemctl.chmod(0o755)
    state = tmp_path / "state"
    state.write_text("active")
    (tmp_path / "state.enabled").write_text("enabled")
    environment = {**os.environ, "HOME": str(tmp_path), "STATE": str(state),
                   "PATH": f"{binary}:{os.environ['PATH']}"}
    for command, mode, output in (("install", "off", ""), ("check", "off", "ok\n"),
                                  ("install", "on", ""), ("check", "on", "ok\n")):
        done = subprocess.run(
            (sys.executable, "-m", "automation.legacy_services", command,
             "--name", "report-hub", "--mode", mode),
            env=environment, capture_output=True, text=True, check=False, timeout=10,
        )
        assert done.returncode == 0, done.stderr
        assert done.stdout == output
    assert state.read_text() == "active"


class _Systemd:
    """A user manager that keeps enablement apart from the running state, as systemd does."""

    def __init__(self, units):
        self.active = {unit: True for unit in units}
        self.enabled = {unit: True for unit in units}
        self.calls = []

    def __call__(self, argv):
        self.calls.append(argv)
        verb, unit = argv[2], argv[-1]
        now = "--now" in argv
        if verb in {"stop", "start"} or (verb in {"disable", "enable"} and now):
            self.active[unit] = verb in {"start", "enable"}
        if verb in {"disable", "enable"}:
            self.enabled[unit] = verb == "enable"
        if verb in {"stop", "start", "disable", "enable"}:
            return 0, ""
        if verb == "is-active":
            return (0, "active") if self.active[unit] else (3, "inactive")
        if verb == "is-enabled":
            return (0, "enabled") if self.enabled[unit] else (1, "disabled")
        return 0, "loaded"

    def reboot(self):
        self.active = dict(self.enabled)


@pytest.mark.parametrize("name", ["report-hub", "hermes-dashboard"])
def test_a_released_off_view_stays_off_after_a_reboot(tmp_path, name):
    """2026-12-02: a node reboot brought back an enabled view that the release had only stopped."""
    systemd = _Systemd(services.UNITS[name])
    assert services.install(tmp_path, name, "off", systemd) == 0
    systemd.reboot()
    assert not any(systemd.active.values())
    assert services.check(tmp_path, name, "off", systemd) == "ok"
    assert services.install(tmp_path, name, "on", systemd) == 0
    systemd.reboot()
    assert all(systemd.active.values())


def test_a_stopped_view_that_is_still_enabled_is_stale_before_the_reboot(tmp_path):
    marker = services.marker_path(tmp_path, "hermes-dashboard")
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"off")
    systemd = _Systemd(services.UNITS["hermes-dashboard"])
    systemd.active = dict.fromkeys(systemd.active, False)
    assert services.check(tmp_path, "hermes-dashboard", "off", systemd) == "stale"
