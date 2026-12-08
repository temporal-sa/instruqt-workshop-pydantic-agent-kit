"""End-to-end deterministic guardrail tests for Challenge 04.

Drives exercises/04-guardrails-retries/{practice,solution}/{workflow,worker,starter}.py
against a real `temporal server start-dev`, real VendorGate Mock ERP HTTP service,
and deterministic FakeLLMServer over the OPENAI_BASE_URL seam.
"""

from __future__ import annotations

import json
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
PRACTICE_DIR = REPO_ROOT / "exercises" / "04-guardrails-retries" / "practice"
SOLUTION_DIR = REPO_ROOT / "exercises" / "04-guardrails-retries" / "solution"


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


def test_unedited_practice_starts_from_ch03_and_retries_403_endlessly(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch04-practice-endless-403"

    worker = _start_worker(PRACTICE_DIR / "worker.py", env)
    try:
        starter = subprocess.run(
            [
                sys.executable,
                str(PRACTICE_DIR / "starter.py"),
                "shadow-data",
                "--workflow-id",
                workflow_id,
                "--no-wait",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert starter.returncode == 0, f"starter failed:\n{starter.stdout}\n{starter.stderr}"

        # Unedited Challenge 04 practice/ starts from Challenge 03's code and retries HTTP 403
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
            shadow = audit["vendors"].get("shadow-data", {})
            if shadow.get("erp_sync_attempts", 0) >= 2:
                break
            time.sleep(0.25)
        else:
            raise AssertionError("Expected unedited Ch04 practice/ to retry shadow-data HTTP 403")

        desc = subprocess.run(
            ["temporal", "workflow", "describe", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        status_str = str(json.loads(desc.stdout).get("workflowExecutionInfo", {}).get("status", ""))
        assert "RUNNING" in status_str.upper(), f"Expected RUNNING retry loop, got: {status_str}"

        subprocess.run(
            ["temporal", "workflow", "terminate", "-w", workflow_id, "--address", temporal_address, "--reason", "test cleanup"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
    finally:
        _stop_process(worker)


def test_solution_fails_fast_on_prohibited_vendor_403_attempt_one(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch04-policy-denial-shadow-data"

    worker = _start_worker(SOLUTION_DIR / "worker.py", env)
    try:
        starter = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "shadow-data",
                "--workflow-id",
                workflow_id,
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert starter.returncode != 0, f"Expected fast failure for shadow-data, got rc=0:\n{starter.stdout}"
        combined = f"{starter.stdout}\n{starter.stderr}"
        assert "Workflow Failed Fast" in combined
        assert "403" in combined

        # Verify Temporal workflow status is FAILED
        desc = subprocess.run(
            ["temporal", "workflow", "describe", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        desc_json = json.loads(desc.stdout)
        status_str = str(desc_json.get("workflowExecutionInfo", {}).get("status", ""))
        assert "FAILED" in status_str.upper(), f"Expected FAILED workflow, got: {status_str}"

        # Verify Temporal Event History shows max(attempt) == 1 and non-retryable PolicyDenialError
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
        assert max(attempts) == 1, f"Expected fast failure with max(attempt) == 1, got attempts={attempts}"

        failed_attrs = [
            ev["activityTaskFailedEventAttributes"]
            for ev in events
            if "activityTaskFailedEventAttributes" in ev
        ]
        assert failed_attrs, "Expected ActivityTaskFailed event in workflow history"
        app_failure = failed_attrs[-1].get("failure", {}).get("applicationFailureInfo", {})
        assert app_failure.get("type") == "PolicyDenialError"
        assert app_failure.get("nonRetryable") is True

        # Verify VendorGate ERP only received ONE sync attempt for shadow-data (zero retries)
        audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        shadow = audit["vendors"]["shadow-data"]
        assert shadow["erp_sync_attempts"] == 1
        assert shadow["erp_sync_failures"] == 1
        assert shadow["erp_sync_successes"] == 0
    finally:
        _stop_process(worker)


def test_solution_preserves_503_retries_and_recovers_with_exact_once_provisioning(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch04-chaos-503-recovery-acme-cloud"

    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()

    worker = _start_worker(SOLUTION_DIR / "worker.py", env)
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

        # Wait until provision succeeded and sync_to_erp hit transient 503 at least once
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            if worker.poll() is not None:
                out, err = worker.communicate(timeout=5)
                raise AssertionError(f"worker exited unexpectedly:\nstdout:\n{out}\nstderr:\n{err}")
            audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
            acme = audit["vendors"].get("acme-cloud", {})
            if acme.get("provision_count", 0) >= 1 and acme.get("erp_sync_failures", 0) >= 1:
                break
            time.sleep(0.25)
        else:
            raise AssertionError("Timed out waiting for sync_to_erp to hit chaos 503")

        # Confirm workflow is still RUNNING while retrying 503
        desc = subprocess.run(
            ["temporal", "workflow", "describe", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        status_str = str(json.loads(desc.stdout).get("workflowExecutionInfo", {}).get("status", ""))
        assert "RUNNING" in status_str.upper(), f"Expected RUNNING workflow during 503 outage, got: {status_str}"

        # Turn chaos OFF and confirm workflow recovers and completes cleanly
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

        final_audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        acme_final = final_audit["vendors"]["acme-cloud"]
        assert acme_final["provision_count"] == 1
        assert acme_final["erp_sync_failures"] >= 1
        assert acme_final["erp_sync_successes"] == 1

        # Verify Temporal Event History recorded retries (max(attempt) > 1)
        show = subprocess.run(
            ["temporal", "workflow", "show", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        events = json.loads(show.stdout).get("events", [])
        attempts = [
            int(ev["activityTaskStartedEventAttributes"].get("attempt", 1))
            for ev in events
            if "activityTaskStartedEventAttributes" in ev
        ]
        assert max(attempts) > 1, f"Expected retries for transient 503, got attempts={attempts}"
    finally:
        _stop_process(worker)
        if starter_proc is not None:
            _stop_process(starter_proc)


def test_solution_happy_path_with_chaos_off_succeeds_without_misclassifying_200(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch04-happy-path-acme-cloud"

    worker = _start_worker(SOLUTION_DIR / "worker.py", env)
    try:
        starter = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "acme-cloud",
                "--workflow-id",
                workflow_id,
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert starter.returncode == 0, f"starter failed:\nstdout:\n{starter.stdout}\nstderr:\n{starter.stderr}"
        marker = "=== Structured OnboardingDecision ==="
        assert marker in starter.stdout
        decision = json.loads(starter.stdout.split(marker, 1)[1].strip())
        assert decision["vendor_id"] == "acme-cloud"
        assert decision["status"] == "approved"
        assert decision["po_number"] == "PO-ACME-CLOUD-0001"
        assert decision["erp_record_id"] == "ERP-ACME-CLOUD-0001"

        show = subprocess.run(
            ["temporal", "workflow", "show", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        events = json.loads(show.stdout).get("events", [])
        attempts = [
            int(ev["activityTaskStartedEventAttributes"].get("attempt", 1))
            for ev in events
            if "activityTaskStartedEventAttributes" in ev
        ]
        assert attempts and max(attempts) == 1
    finally:
        _stop_process(worker)


