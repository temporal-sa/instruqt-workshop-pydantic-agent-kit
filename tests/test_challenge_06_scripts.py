"""Behavioral tests for Challenge 06 (Bonus) Instruqt lifecycle scripts."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Iterator

import httpx
import pytest
from werkzeug.serving import make_server

from tests.fake_llm import FakeLLMServer
from vendorgate.erp_service import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
CH06_DIR = REPO_ROOT / "instruqt" / "06-bonus-agent-kit-console"
SETUP_SCRIPT = CH06_DIR / "setup-workstation"
CHECK_SCRIPT = CH06_DIR / "check-workstation"
SOLVE_SCRIPT = CH06_DIR / "solve-workstation"
SOLUTION_DIR = REPO_ROOT / "exercises" / "06-agent-kit" / "solution"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _clean_env(
    *,
    erp_url: str,
    temporal_address: str,
    llm_base_url: str | None = None,
    console_port: int | None = None,
) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    env["VENDORGATE_URL"] = erp_url
    env["TEMPORAL_ADDRESS"] = temporal_address
    if llm_base_url is not None:
        env["OPENAI_BASE_URL"] = llm_base_url
        env["OPENAI_API_KEY"] = "test-key"
        env["LLM_MODEL"] = "gemini-4-hydrogen"
    if console_port is not None:
        env["AGENT_CONSOLE_PORT"] = str(console_port)
        env["AGENT_CONSOLE_URL"] = f"http://127.0.0.1:{console_port}"
    return env


@pytest.fixture()
def erp_url() -> Iterator[str]:
    app = create_app(delay_seconds=0.0)
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture()
def fake_llm() -> Iterator[FakeLLMServer]:
    with FakeLLMServer() as server:
        yield server


@pytest.fixture()
def temporal_address() -> Iterator[str]:
    if shutil.which("temporal") is None:
        pytest.skip("temporal CLI is not installed")

    grpc_port = _free_port()
    ui_port = _free_port()
    address = f"127.0.0.1:{grpc_port}"

    proc = subprocess.Popen(
        [
            "temporal",
            "server",
            "start-dev",
            "--ip",
            "127.0.0.1",
            "--port",
            str(grpc_port),
            "--ui-port",
            str(ui_port),
            "--log-level",
            "error",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            health = subprocess.run(
                ["temporal", "operator", "cluster", "health", "--address", address],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if health.returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError(f"Temporal dev server did not become healthy at {address}")

        yield address
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_setup_workstation_disables_chaos_and_resets_audit(erp_url: str) -> None:
    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()
    httpx.post(f"{erp_url}/vendors/hyperion-ai/provision", json={}, timeout=5).raise_for_status()

    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url

    result = subprocess.run(
        ["bash", str(SETUP_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr

    audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
    assert audit["chaos_mode"] is False
    assert audit["total_provisions"] == 0


def test_check_workstation_is_lenient_and_never_blocks_bonus_completion() -> None:
    """Challenge 06 is an optional bonus: check-workstation exits 0 even if Console isn't running."""
    dead_console_port = _free_port()
    env = _clean_env(
        erp_url=f"http://127.0.0.1:{_free_port()}",
        temporal_address=f"127.0.0.1:{_free_port()}",
        console_port=dead_console_port,
    )

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "bonus" in (result.stdout + result.stderr).lower()


def test_check_workstation_reports_live_console_when_running(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    console_port = _free_port()
    console_url = f"http://127.0.0.1:{console_port}"
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
        console_port=console_port,
    )

    console = subprocess.Popen(
        [sys.executable, str(SOLUTION_DIR / "console.py")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{console_url}/api/agents", timeout=2.0).status_code == 200:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.25)
        else:
            raise AssertionError("Console did not become ready")

        result = subprocess.run(
            ["bash", str(CHECK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        assert "console" in result.stdout.lower()
    finally:
        if console.poll() is None:
            console.terminate()
            console.wait(timeout=5)


def test_solve_workstation_copies_solution_drives_console_session_and_passes_check(
    tmp_path: Path,
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    shutil.copytree(
        REPO_ROOT / "exercises" / "06-agent-kit",
        tmp_path / "exercises" / "06-agent-kit",
    )
    shutil.copytree(REPO_ROOT / "vendorgate", tmp_path / "vendorgate")
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copy2(REPO_ROOT / "uv.lock", tmp_path / "uv.lock")

    console_port = _free_port()
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
        console_port=console_port,
    )
    env["WORKSHOP_DIR"] = str(tmp_path)
    env["PYTHON_BIN"] = sys.executable

    solve = subprocess.run(
        ["bash", str(SOLVE_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert solve.returncode == 0, f"stdout:\n{solve.stdout}\nstderr:\n{solve.stderr}"

    for fname in ("agent.py", "workflow.py", "worker.py", "console.py"):
        assert (tmp_path / "exercises" / "06-agent-kit" / "practice" / fname).read_text() == (
            tmp_path / "exercises" / "06-agent-kit" / "solution" / fname
        ).read_text()

    audit = httpx.get(f"{erp_url}/audit", timeout=5.0).json()
    assert audit["vendors"]["hyperion-ai"]["provision_count"] == 1

    check = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"
    assert "vendoronboardingagent" in check.stdout.lower()


def test_challenge_06_scripts_pass_bash_syntax_check() -> None:
    for script in (SETUP_SCRIPT, CHECK_SCRIPT, SOLVE_SCRIPT):
        check = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert check.returncode == 0, f"Syntax error in {script}: {check.stderr}"
