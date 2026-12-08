"""End-to-end durability & crash-recovery tests for Challenge 03.

Drives exercises/03-durable-agent/{practice,solution}/{workflow,worker,starter}.py
against a real `temporal server start-dev`, real VendorGate Mock ERP HTTP service,
and deterministic FakeLLMServer over the OPENAI_BASE_URL seam.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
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
PRACTICE_DIR = REPO_ROOT / "exercises" / "03-durable-agent" / "practice"
SOLUTION_DIR = REPO_ROOT / "exercises" / "03-durable-agent" / "solution"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _clean_env(
    *,
    erp_url: str,
    temporal_address: str,
    llm_base_url: str,
    llm_api_key: str = "test-key",
) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    env["VENDORGATE_URL"] = erp_url
    env["TEMPORAL_ADDRESS"] = temporal_address
    env["OPENAI_BASE_URL"] = llm_base_url
    env["OPENAI_API_KEY"] = llm_api_key
    env["LLM_MODEL"] = "gemini-4-hydrogen"
    return env


@pytest.fixture()
def erp_url() -> Iterator[str]:
    """Start a real VendorGate Mock ERP Flask server on an ephemeral port."""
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
    """Start the deterministic OpenAI-compatible LLM server."""
    with FakeLLMServer() as server:
        yield server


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


def test_unedited_practice_starts_from_ch02_agent_and_fails_on_workflow_todo(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )

    # Challenge 03 practice/agent.py starts as Challenge 02's working Pydantic AI agent
    agent_run = subprocess.run(
        [sys.executable, str(PRACTICE_DIR / "agent.py"), "acme-cloud"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert agent_run.returncode == 0, f"stderr:\n{agent_run.stderr}\nstdout:\n{agent_run.stdout}"
    assert "=== Structured OnboardingDecision ===" in agent_run.stdout

    # Meanwhile, the new workflow.py wrapper raises NotImplementedError until TODO 2 is completed
    worker = _start_worker(PRACTICE_DIR / "worker.py", env)
    try:
        starter = subprocess.run(
            [
                sys.executable,
                str(PRACTICE_DIR / "starter.py"),
                "acme-cloud",
                "--workflow-id",
                "ch03-practice-todo-check",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert starter.returncode != 0
        combined = f"{starter.stdout}\n{starter.stderr}"
        assert "TODO 2" in combined or "NotImplementedError" in combined
    finally:
        _stop_process(worker)


def _start_worker(script_path: Path, env: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(script_path)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _stop_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def test_solution_survives_chaos_and_worker_kill_with_exact_once_provisioning(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch03-crash-recovery-acme-cloud"

    # Enable ERP chaos BEFORE starting the workflow
    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()

    worker_1 = _start_worker(SOLUTION_DIR / "worker.py", env)
    worker_2: subprocess.Popen[str] | None = None
    starter_proc: subprocess.Popen[str] | None = None

    try:
        starter_proc = subprocess.Popen(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "acme-cloud",
                "--workflow-id",
                workflow_id,
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait until provision_vendor succeeded AND sync_to_erp has failed at least once (retrying)
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if worker_1.poll() is not None:
                out, err = worker_1.communicate(timeout=5)
                raise AssertionError(f"worker_1 exited unexpectedly:\nstdout:\n{out}\nstderr:\n{err}")
            audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
            acme = audit["vendors"].get("acme-cloud", {})
            if acme.get("provision_count", 0) >= 1 and acme.get("erp_sync_failures", 0) >= 1:
                break
            time.sleep(0.25)
        else:
            raise AssertionError("Timed out waiting for sync_to_erp to hit chaos 503")

        # Verify workflow is still Running in Temporal while sync_to_erp retries
        desc = subprocess.run(
            ["temporal", "workflow", "describe", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        desc_json = json.loads(desc.stdout)
        status_str = str(desc_json.get("workflowExecutionInfo", {}).get("status", ""))
        assert "RUNNING" in status_str.upper(), f"Expected RUNNING workflow, got: {status_str}"

        llm_calls_before_kill = len(fake_llm.requests)
        assert llm_calls_before_kill >= 4

        # Simulate a hard worker crash mid-retry (SIGKILL)
        os.kill(worker_1.pid, signal.SIGKILL)
        worker_1.wait(timeout=5)

        # Start a fresh Worker and turn ERP chaos OFF
        worker_2 = _start_worker(SOLUTION_DIR / "worker.py", env)
        httpx.post(f"{erp_url}/chaos/off", timeout=5).raise_for_status()

        starter_out, starter_err = starter_proc.communicate(timeout=30)
        assert starter_proc.returncode == 0, f"starter failed:\nstdout:\n{starter_out}\nstderr:\n{starter_err}"

        marker = "=== Structured OnboardingDecision ==="
        assert marker in starter_out
        decision = json.loads(starter_out.split(marker, 1)[1].strip())
        assert decision["vendor_id"] == "acme-cloud"
        assert decision["status"] == "approved"
        assert decision["po_number"] == "PO-ACME-CLOUD-0001"
        assert decision["erp_record_id"] == "ERP-ACME-CLOUD-0001"

        # Verify exact-once provisioning and real retry recovery in VendorGate audit ledger
        final_audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        acme_final = final_audit["vendors"]["acme-cloud"]
        assert acme_final["provision_count"] == 1
        assert acme_final["total_budget_reserved_usd"] == 48000
        assert acme_final["erp_sync_failures"] >= 1
        assert acme_final["erp_sync_successes"] == 1

        # Verify zero prior LLM turns re-executed after worker crash (only the final summary turn ran)
        assert len(fake_llm.requests) == llm_calls_before_kill + 1

        # Verify Temporal Event History recorded real retries (max(attempt) > 1)
        show = subprocess.run(
            ["temporal", "workflow", "show", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        history = json.loads(show.stdout)
        events = history.get("events", [])
        attempts = [
            int(ev["activityTaskStartedEventAttributes"].get("attempt", 1))
            for ev in events
            if "activityTaskStartedEventAttributes" in ev
        ]
        assert attempts, "Expected ActivityTaskStarted events in workflow history"
        assert max(attempts) > 1, f"Expected max(attempt) > 1, got attempts={attempts}"

        # Confirm exact activity counts in Temporal history: 5 model_request + 4 call_tool
        # (no prior model calls or side-effecting tool calls were re-scheduled after worker kill)
        scheduled_types = [
            ev["activityTaskScheduledEventAttributes"]["activityType"]["name"]
            for ev in events
            if "activityTaskScheduledEventAttributes" in ev
        ]
        model_events = [name for name in scheduled_types if name.endswith("__model_request")]
        tool_events = [name for name in scheduled_types if name.endswith("__call_tool")]
        assert len(model_events) == 5, f"Expected 5 model_request activities, got {scheduled_types}"
        assert len(tool_events) == 4, f"Expected 4 call_tool activities, got {scheduled_types}"
    finally:
        _stop_process(worker_1)
        if worker_2 is not None:
            _stop_process(worker_2)
        if starter_proc is not None:
            _stop_process(starter_proc)
