"""The Windows launchers stay wired to the Python tool (ADR 0022)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_batch_files_call_their_powershell_scripts() -> None:
    assert r"scripts\demo-start.ps1" in (ROOT / "demo-start.bat").read_text("utf-8")
    assert r"scripts\demo-stop.ps1" in (ROOT / "demo-stop.bat").read_text("utf-8")


def test_start_script_waits_for_docker_then_runs_the_tool() -> None:
    ps = (ROOT / "scripts/demo-start.ps1").read_text("utf-8")
    assert "Docker Desktop.exe" in ps and "docker info" in ps
    assert ps.index("docker info") < ps.index(r"tools\tunnel_demo.py start")


def test_stop_script_uses_the_tool_and_keeps_data() -> None:
    ps = (ROOT / "scripts/demo-stop.ps1").read_text("utf-8")
    assert "tunnel_demo.py stop" in ps
    tool = (ROOT / "tools/tunnel_demo.py").read_text("utf-8")
    assert '"down", "-v"' not in tool and "--volumes" not in tool
