"""Behavioral tests for Challenge 04 Instruqt lifecycle scripts."""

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
CH04_DIR = REPO_ROOT / "instruqt" / "04-deterministic-guardrails"
SETUP_SCRIPT = CH04_DIR / "setup-workstation"
CHECK_SCRIPT = CH04_DIR / "check-workstation"
SOLVE_SCRIPT = CH04_DIR / "solve-workstation"
SOLUTION_DIR = REPO_ROOT / "exercises" / "04-guardrails-retries" / "solution"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _clean_env(
    *,
    erp_url: str,
    temporal_address: str,
    llm_base_url: str | None = None,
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
        env["LLM_MODEL"] = "gemini-neon"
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


def test_check_workstation_fails_when_temporal_or_erp_is_down(erp_url: str) -> None:
    dead_port = _free_port()
    env = _clean_env(
        erp_url=f"http://127.0.0.1:{dead_port}",
        temporal_address=f"127.0.0.1:{_free_port()}",
    )

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "Temporal" in combined or "VendorGate" in combined

    env_erp_up = _clean_env(erp_url=erp_url, temporal_address=f"127.0.0.1:{_free_port()}")
    result2 = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env_erp_up,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result2.returncode != 0
    assert "temporal server start-dev" in (result2.stdout + result2.stderr)


def test_check_workstation_requires_both_fast_failed_policy_denial_and_completed_happy_path(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )

    worker = subprocess.Popen(
        [sys.executable, str(SOLUTION_DIR / "worker.py")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Run ONLY shadow-data (fast fail) without happy-path regression -> check must FAIL
        shadow_run = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "shadow-data",
                "--workflow-id",
                "ch04-only-shadow",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert shadow_run.returncode != 0

        check_missing_happy = subprocess.run(
            ["bash", str(CHECK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert check_missing_happy.returncode != 0
        combined = (check_missing_happy.stdout + check_missing_happy.stderr).lower()
        assert "acme-cloud" in combined or "completed" in combined

        # Now run acme-cloud happy path -> check must PASS!
        acme_run = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "acme-cloud",
                "--workflow-id",
                "ch04-happy-acme",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert acme_run.returncode == 0, f"stdout:\n{acme_run.stdout}\nstderr:\n{acme_run.stderr}"

        check_pass = subprocess.run(
            ["bash", str(CHECK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert check_pass.returncode == 0, f"stdout:\n{check_pass.stdout}\nstderr:\n{check_pass.stderr}"
    finally:
        worker.terminate()
        worker.wait(timeout=5)


def test_check_workstation_diagnoses_flipped_4xx_comparison_catching_200(
    tmp_path: Path,
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    """When a learner flips the 4xx check so it catches 200 OK, check prints a targeted hint."""
    broken_dir = tmp_path / "broken_ch04"
    shutil.copytree(SOLUTION_DIR, broken_dir)
    wf_path = broken_dir / "workflow.py"
    original = wf_path.read_text(encoding="utf-8")
    # Introduce the classic flipped comparison bug: catches 200 OK as PolicyDenialError
    assert "if 400 <= resp.status_code < 500:" in original
    wf_path.write_text(
        original.replace("if 400 <= resp.status_code < 500:", "if resp.status_code < 500:"),
        encoding="utf-8",
    )

    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )

    worker = subprocess.Popen(
        [sys.executable, str(broken_dir / "worker.py")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Both shadow-data and acme-cloud will fail fast on HTTP 200!
        subprocess.run(
            [
                sys.executable,
                str(broken_dir / "starter.py"),
                "acme-cloud",
                "--workflow-id",
                "ch04-flipped-200-acme",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
    finally:
        worker.terminate()
        worker.wait(timeout=5)

    check = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert check.returncode != 0
    combined = check.stdout + check.stderr
    assert "200" in combined
    assert "400 <= resp.status_code < 500" in combined


def test_solve_workstation_copies_solution_and_passes_check(
    tmp_path: Path,
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    shutil.copytree(
        REPO_ROOT / "exercises" / "04-guardrails-retries",
        tmp_path / "exercises" / "04-guardrails-retries",
    )
    shutil.copytree(REPO_ROOT / "vendorgate", tmp_path / "vendorgate")
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copy2(REPO_ROOT / "uv.lock", tmp_path / "uv.lock")

    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    env["WORKSHOP_DIR"] = str(tmp_path)
    env["PYTHON_BIN"] = sys.executable

    solve = subprocess.run(
        ["bash", str(SOLVE_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert solve.returncode == 0, f"stdout:\n{solve.stdout}\nstderr:\n{solve.stderr}"

    for fname in ("workflow.py", "worker.py", "starter.py"):
        assert (tmp_path / "exercises" / "04-guardrails-retries" / "practice" / fname).read_text() == (
            tmp_path / "exercises" / "04-guardrails-retries" / "solution" / fname
        ).read_text()

    check = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"


def test_challenge_04_scripts_pass_bash_syntax_check() -> None:
    for script in (SETUP_SCRIPT, CHECK_SCRIPT, SOLVE_SCRIPT):
        check = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert check.returncode == 0, f"Syntax error in {script}: {check.stderr}"
