"""Behavioral tests for Challenge 02 Instruqt lifecycle scripts."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Iterator

import httpx
import pytest
from werkzeug.serving import make_server

from tests.fake_llm import FakeLLMServer
from vendorgate.erp_service import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
CH02_DIR = REPO_ROOT / "instruqt" / "02-adopt-pydantic-ai"
SETUP_SCRIPT = CH02_DIR / "setup-workstation"
CHECK_SCRIPT = CH02_DIR / "check-workstation"
SOLVE_SCRIPT = CH02_DIR / "solve-workstation"
SOLUTION_AGENT = REPO_ROOT / "exercises" / "02-pydantic-ai" / "solution" / "agent.py"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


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


def test_setup_workstation_resets_erp_chaos_and_audit(erp_url: str) -> None:
    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()
    httpx.post(f"{erp_url}/vendors/acme-cloud/provision", json={}, timeout=5).raise_for_status()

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


def test_check_workstation_fails_when_erp_is_down() -> None:
    dead_port = _free_port()
    env = dict(os.environ)
    env["VENDORGATE_URL"] = f"http://127.0.0.1:{dead_port}"

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "VendorGate" in combined
    assert "vendorgate.erp_service" in combined


def test_check_workstation_fails_before_any_successful_onboarding(erp_url: str) -> None:
    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "onboarding" in combined.lower() or "erp" in combined.lower()
    assert "02-pydantic-ai" in combined


def test_check_workstation_fails_when_chaos_mode_left_enabled(
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    # Run solution cleanly first, then turn chaos on
    agent_env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    agent_env["VENDORGATE_URL"] = erp_url
    agent_env["OPENAI_BASE_URL"] = fake_llm.base_url
    agent_env["OPENAI_API_KEY"] = "test-key"
    agent_env["LLM_MODEL"] = "gemini-4-hydrogen"

    run = subprocess.run(
        [sys.executable, str(SOLUTION_AGENT), "acme-cloud"],
        cwd=str(REPO_ROOT),
        env=agent_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, run.stderr

    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()

    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url
    check = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert check.returncode != 0
    combined = check.stdout + check.stderr
    assert "chaos" in combined.lower()


def test_check_workstation_passes_after_solution_run(
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    agent_env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    agent_env["VENDORGATE_URL"] = erp_url
    agent_env["OPENAI_BASE_URL"] = fake_llm.base_url
    agent_env["OPENAI_API_KEY"] = "test-key"
    agent_env["LLM_MODEL"] = "gemini-4-hydrogen"

    run = subprocess.run(
        [sys.executable, str(SOLUTION_AGENT), "acme-cloud"],
        cwd=str(REPO_ROOT),
        env=agent_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, run.stderr

    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url
    check = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"


def test_solve_workstation_copies_solution_and_passes_check(
    tmp_path: Path,
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    # Stage an isolated workshop copy so solve-workstation does not mutate repo practice/
    shutil.copytree(REPO_ROOT / "exercises" / "02-pydantic-ai", tmp_path / "exercises" / "02-pydantic-ai")
    shutil.copytree(REPO_ROOT / "vendorgate", tmp_path / "vendorgate")
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copy2(REPO_ROOT / "uv.lock", tmp_path / "uv.lock")

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    env["WORKSHOP_DIR"] = str(tmp_path)
    env["VENDORGATE_URL"] = erp_url
    env["OPENAI_BASE_URL"] = fake_llm.base_url
    env["OPENAI_API_KEY"] = "test-key"
    env["LLM_MODEL"] = "gemini-4-hydrogen"
    env["PYTHON_BIN"] = sys.executable

    solve = subprocess.run(
        ["bash", str(SOLVE_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert solve.returncode == 0, f"stdout:\n{solve.stdout}\nstderr:\n{solve.stderr}"

    # Verify practice/agent.py now matches solution/agent.py
    assert (tmp_path / "exercises" / "02-pydantic-ai" / "practice" / "agent.py").read_text() == (
        tmp_path / "exercises" / "02-pydantic-ai" / "solution" / "agent.py"
    ).read_text()

    check = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"


def test_challenge_02_scripts_pass_bash_syntax_check() -> None:
    for script in (SETUP_SCRIPT, CHECK_SCRIPT, SOLVE_SCRIPT):
        check = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert check.returncode == 0, f"Syntax error in {script}: {check.stderr}"
