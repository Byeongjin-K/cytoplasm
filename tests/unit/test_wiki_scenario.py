from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import unit_node


_REPO = Path(__file__).resolve().parents[2]
_SCENARIO = _REPO / "skills" / "wiki" / "scripts" / "scenario.sh"


def _run_scenario(tmp_path: Path, path: str) -> subprocess.CompletedProcess[str]:
    runtime = tmp_path / "runtime"
    _ = runtime.mkdir()
    _ = shutil.copytree(_REPO / "automation", runtime / "automation")
    environment = {
        **unit_node.env(),
        "AUTOPHAGY_DEMO_SECRET": "DUMMY-wiki-scenario",
        "AUTOPHAGY_REPO_ROOT": str(runtime),
        "HOME": str(tmp_path),
        "INTEROP_RUNTIME": str(runtime),
        "PATH": path,
    }
    return subprocess.run(
        ["bash", str(_SCENARIO)],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        env=environment,
        text=True,
    )


def test_wiki_scenario_runs_with_staged_interop_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Given: an isolated runtime and a parent credential excluded from the allowlist.
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "DUMMY-parent-only")

    # When: the wiki scenario runs outside the source checkout.
    result = _run_scenario(tmp_path, os.environ["PATH"])

    # Then: the staged signed-confirm path completes fully offline.
    assert result.returncode == 0, result.stderr
    assert "SCENARIO-PASS leg=signed-confirm" in result.stdout


def test_wiki_scenario_finds_a_match_in_long_cli_output(tmp_path: Path) -> None:
    # Given: python3 answers wiki_cli query/backlinks with the real result and then 2,000,000 more lines, so a
    # check that stops reading at its first match leaves the writer holding bytes. Through a pipe into grep -q
    # under pipefail that writer dies of SIGPIPE and a found match reads as a miss (PR #282's first CI run).
    shim = tmp_path / "shim"
    _ = shim.mkdir()
    python3 = shim / "python3"
    _ = python3.write_text(
        "#!/usr/bin/env bash\n"
        f'"{sys.executable}" "$@"; rc=$?\n'
        'case " $* " in *"wiki_cli.py query "*|*"wiki_cli.py backlinks "*)\n'
        f'  "{sys.executable}" -c \'import sys; sys.stdout.write("pad\\n" * 2000000)\' || exit $?;;\n'
        "esac\n"
        "exit $rc\n",
        encoding="utf-8",
    )
    python3.chmod(0o755)

    # When
    result = _run_scenario(tmp_path, f"{shim}{os.pathsep}{os.environ['PATH']}")

    # Then: every output check still sees its match.
    assert result.returncode == 0, result.stderr[-2000:]
    assert "SCENARIO-PASS leg=signed-confirm" in result.stdout
