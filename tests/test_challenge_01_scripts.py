"""Behavioral tests for Challenge 01 Instruqt lifecycle scripts and track setup."""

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
CH01_DIR = REPO_ROOT / "instruqt" / "01-meet-the-naive-agent"
CHECK_SCRIPT = CH01_DIR / "check-workstation"
SETUP_SCRIPT = CH01_DIR / "setup-workstation"
SOLVE_SCRIPT = CH01_DIR / "solve-workstation"
TRACK_SETUP_SCRIPT = REPO_ROOT / "instruqt" / "track_scripts" / "setup-workstation"
CONFIG_YML = REPO_ROOT / "instruqt" / "config.yml"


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
def temporal_address() -> Iterator[str]:
    """Start a real ephemeral `temporal server start-dev` instance."""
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


def test_check_workstation_fails_with_erp_hint_when_erp_is_down() -> None:
    dead_erp_port = _free_port()
    dead_temporal_port = _free_port()

    env = dict(os.environ)
    env["VENDORGATE_URL"] = f"http://127.0.0.1:{dead_erp_port}"
    env["TEMPORAL_ADDRESS"] = f"127.0.0.1:{dead_temporal_port}"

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


def test_check_workstation_fails_with_temporal_hint_when_temporal_is_down(erp_url: str) -> None:
    dead_temporal_port = _free_port()

    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url
    env["TEMPORAL_ADDRESS"] = f"127.0.0.1:{dead_temporal_port}"

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "Temporal" in combined
    assert "temporal server start-dev" in combined


def test_check_workstation_fails_when_audit_is_empty(
    erp_url: str,
    temporal_address: str,
) -> None:
    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url
    env["TEMPORAL_ADDRESS"] = temporal_address

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "naive_agent.py" in combined
    assert "total_provisions" in combined or "/audit" in combined


def test_check_workstation_passes_when_erp_temporal_and_audit_are_ready(
    erp_url: str,
    temporal_address: str,
) -> None:
    httpx.post(f"{erp_url}/vendors/acme-cloud/provision", json={}, timeout=5).raise_for_status()

    env = dict(os.environ)
    env["VENDORGATE_URL"] = erp_url
    env["TEMPORAL_ADDRESS"] = temporal_address

    result = subprocess.run(
        ["bash", str(CHECK_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "healthy" in result.stdout.lower()


def test_solve_workstation_runs_naive_agent_and_passes_check(
    tmp_path: Path,
    erp_url: str,
    temporal_address: str,
) -> None:
    shutil.copytree(
        REPO_ROOT / "exercises" / "01-naive-agent",
        tmp_path / "exercises" / "01-naive-agent",
    )
    shutil.copytree(REPO_ROOT / "vendorgate", tmp_path / "vendorgate")
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copy2(REPO_ROOT / "uv.lock", tmp_path / "uv.lock")

    with FakeLLMServer() as fake_llm:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
        }
        env.update(
            {
                "WORKSHOP_DIR": str(tmp_path),
                "PYTHONPATH": str(tmp_path),
                "PYTHON_BIN": sys.executable,
                "VENDORGATE_URL": erp_url,
                "TEMPORAL_ADDRESS": temporal_address,
                "OPENAI_BASE_URL": fake_llm.base_url,
                "OPENAI_API_KEY": "test-key",
                "LLM_MODEL": "gemini-4-hydrogen",
            }
        )

        solve = subprocess.run(
            ["bash", str(SOLVE_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert solve.returncode == 0, f"stdout:\n{solve.stdout}\nstderr:\n{solve.stderr}"

        audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        assert audit["total_provisions"] >= 1
        assert audit["vendors"]["acme-cloud"]["provision_count"] == 1

        check = subprocess.run(
            ["bash", str(CHECK_SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert check.returncode == 0, f"stdout:\n{check.stdout}\nstderr:\n{check.stderr}"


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


def test_lifecycle_and_track_scripts_syntax_and_secret_broker_contract() -> None:
    for script in (TRACK_SETUP_SCRIPT, SETUP_SCRIPT, CHECK_SCRIPT, SOLVE_SCRIPT):
        check = subprocess.run(
            ["bash", "-n", str(script)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert check.returncode == 0, f"Syntax error in {script}: {check.stderr}"

    track_setup_text = TRACK_SETUP_SCRIPT.read_text(encoding="utf-8")
    assert "TEMPORAL_LITELLM_BROKER_SECRET" in track_setup_text
    assert "secret-broker litellm" in track_setup_text
    assert "gemini-4-hydrogen" in track_setup_text
    assert "/root/.litellm-env" in track_setup_text

    config_text = CONFIG_YML.read_text(encoding="utf-8")
    assert "TEMPORAL_LITELLM_BROKER_SECRET" in config_text
