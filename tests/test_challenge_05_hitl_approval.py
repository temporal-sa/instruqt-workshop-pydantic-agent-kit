"""End-to-end HITL Legal Approval tests for Challenge 05.

Drives exercises/05-hitl-approval/{practice,solution}/{workflow,worker,starter,approve}.py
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
PRACTICE_DIR = REPO_ROOT / "exercises" / "05-hitl-approval" / "practice"
SOLUTION_DIR = REPO_ROOT / "exercises" / "05-hitl-approval" / "solution"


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


def test_unedited_practice_starts_ungoverned_and_provisions_without_human_approval(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch05-practice-ungoverned-hyperion"

    worker = _start_worker(PRACTICE_DIR / "worker.py", env)
    try:
        starter = subprocess.run(
            [
                sys.executable,
                str(PRACTICE_DIR / "starter.py"),
                "hyperion-ai",
                "--workflow-id",
                workflow_id,
                "--approval-timeout",
                "10",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert starter.returncode == 0, f"stdout:\n{starter.stdout}\nstderr:\n{starter.stderr}"

        # Unedited Challenge 05 practice/ reproduces Challenge 04's ungoverned behavior:
        # hyperion-ai is provisioned without any human approval signal!
        audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        assert audit["vendors"]["hyperion-ai"]["provision_count"] == 1

        show = subprocess.run(
            ["temporal", "workflow", "show", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        event_types = [str(ev.get("eventType", "")) for ev in json.loads(show.stdout).get("events", [])]
        assert not any(
            "WORKFLOW_EXECUTION_SIGNALED" in et.upper() or "WorkflowExecutionSignaled" in et
            for et in event_types
        )
    finally:
        _stop_process(worker)


def _poll_approval_status(
    script_dir: Path,
    workflow_id: str,
    env: dict[str, str],
    *,
    expected_status: str,
    timeout: float = 30.0,
) -> dict[str, object]:
    deadline = time.monotonic() + timeout
    last_err = ""
    while time.monotonic() < deadline:
        proc = subprocess.run(
            [sys.executable, str(script_dir / "approve.py"), "status", workflow_id],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if proc.returncode == 0:
            try:
                data = json.loads(proc.stdout)
                if data.get("status") == expected_status:
                    return data
            except json.JSONDecodeError:
                pass
        last_err = proc.stderr or proc.stdout
        time.sleep(0.25)
    raise AssertionError(
        f"Timed out waiting for status={expected_status!r} on {workflow_id}. Last output:\n{last_err}"
    )


def test_solution_pauses_survives_worker_sigkill_and_resumes_on_signal_without_reprompting(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch05-hitl-approve-hyperion"

    worker_1 = _start_worker(SOLUTION_DIR / "worker.py", env)
    worker_2: subprocess.Popen[str] | None = None
    starter_proc: subprocess.Popen[str] | None = None
    try:
        starter_proc = subprocess.Popen(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "hyperion-ai",
                "--workflow-id",
                workflow_id,
                "--approval-timeout",
                "120",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        # Wait until workflow is paused at Legal Counsel approval gate
        context = _poll_approval_status(
            SOLUTION_DIR,
            workflow_id,
            env,
            expected_status="PENDING_LEGAL_REVIEW",
        )
        assert context["vendor_id"] == "hyperion-ai"
        assert context["flagged_clause"]
        assert context["agent_rationale"]

        # While paused, zero provisioning must have occurred
        paused_audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        assert paused_audit["total_provisions"] == 0
        hyperion_paused = paused_audit["vendors"].get("hyperion-ai", {})
        assert hyperion_paused.get("provision_count", 0) == 0

        llm_calls_before_kill = len(fake_llm.requests)
        assert llm_calls_before_kill >= 1

        # Hard-kill worker_1 with SIGKILL while paused at wait_condition
        worker_1.send_signal(signal.SIGKILL)
        worker_1.wait(timeout=5)

        # Start a fresh worker_2 to prove durable recovery with zero lost context
        worker_2 = _start_worker(SOLUTION_DIR / "worker.py", env)

        # Deliver Legal Counsel approval signal via approve.py
        approve = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "approve.py"),
                "approve",
                workflow_id,
                "--reviewer",
                "general-counsel@vendorgate.io",
                "--notes",
                "Approved with liability cap rider",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert approve.returncode == 0, f"approve.py failed:\n{approve.stdout}\n{approve.stderr}"

        starter_out, starter_err = starter_proc.communicate(timeout=30)
        assert starter_proc.returncode == 0, f"starter failed:\n{starter_out}\n{starter_err}"

        marker = "=== Structured OnboardingDecision ==="
        assert marker in starter_out
        decision = json.loads(starter_out.split(marker, 1)[1].strip())
        assert decision["vendor_id"] == "hyperion-ai"
        assert decision["status"] == "approved"
        assert decision["po_number"] == "PO-HYPERION-AI-0001"
        assert decision["erp_record_id"] == "ERP-HYPERION-AI-0001"

        # Verify exactly-once provisioning in VendorGate audit ledger
        final_audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        hyperion_final = final_audit["vendors"]["hyperion-ai"]
        assert hyperion_final["provision_count"] == 1
        assert hyperion_final["erp_sync_successes"] == 1

        # Verify zero re-prompting of earlier assessment/compliance LLM turns after worker kill
        post_kill_requests = fake_llm.requests[llm_calls_before_kill:]
        assert post_kill_requests, "Expected provisioning LLM turns after approval"
        for req in post_kill_requests:
            tool_names = {
                str((t.get("function") or {}).get("name", ""))
                for t in (req.get("tools") or [])
            }
            assert "check_vendor_compliance" not in tool_names, "Assessment LLM re-prompted after kill!"
            assert "review_contract" not in tool_names, "Contract review LLM re-prompted after kill!"

        # Verify Temporal Event History contains WorkflowExecutionSignaled
        show = subprocess.run(
            ["temporal", "workflow", "show", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        events = json.loads(show.stdout).get("events", [])
        event_types = [str(ev.get("eventType", "")) for ev in events]
        assert any(
            "WORKFLOW_EXECUTION_SIGNALED" in et.upper() or "WorkflowExecutionSignaled" in et
            for et in event_types
        ), f"Expected WorkflowExecutionSignaled in history, got: {event_types}"
    finally:
        _stop_process(worker_1)
        if worker_2 is not None:
            _stop_process(worker_2)
        if starter_proc is not None:
            _stop_process(starter_proc)


def test_solution_expires_cleanly_on_timeout_with_timer_fired_and_zero_provisions(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch05-hitl-timeout-hyperion"

    worker = _start_worker(SOLUTION_DIR / "worker.py", env)
    try:
        starter = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "hyperion-ai",
                "--workflow-id",
                workflow_id,
                "--approval-timeout",
                "3",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert starter.returncode == 0, f"starter failed:\n{starter.stdout}\n{starter.stderr}"

        marker = "=== Structured OnboardingDecision ==="
        assert marker in starter.stdout
        decision = json.loads(starter.stdout.split(marker, 1)[1].strip())
        assert decision["vendor_id"] == "hyperion-ai"
        assert decision["status"] == "escalated"
        assert "EXPIRED" in decision["summary"]
        assert decision["po_number"] is None
        assert decision["erp_record_id"] is None

        # Verify query reflects EXPIRED status
        status_proc = subprocess.run(
            [sys.executable, str(SOLUTION_DIR / "approve.py"), "status", workflow_id],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        context = json.loads(status_proc.stdout)
        assert context["status"] == "EXPIRED"

        # Verify zero provisions occurred in VendorGate ERP
        audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        assert audit["total_provisions"] == 0
        hyperion = audit["vendors"].get("hyperion-ai", {})
        assert hyperion.get("provision_count", 0) == 0

        # Verify Temporal Event History contains TimerFired and NOT WorkflowExecutionSignaled
        show = subprocess.run(
            ["temporal", "workflow", "show", "-w", workflow_id, "--address", temporal_address, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        events = json.loads(show.stdout).get("events", [])
        event_types = [str(ev.get("eventType", "")) for ev in events]
        assert any(
            "TIMER_FIRED" in et.upper() or "TimerFired" in et
            for et in event_types
        ), f"Expected TimerFired in history, got: {event_types}"
        assert not any(
            "WORKFLOW_EXECUTION_SIGNALED" in et.upper() or "WorkflowExecutionSignaled" in et
            for et in event_types
        ), f"Did not expect WorkflowExecutionSignaled in timeout history, got: {event_types}"
    finally:
        _stop_process(worker)


def test_solution_handles_explicit_rejection_without_provisioning(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch05-hitl-reject-hyperion"

    worker = _start_worker(SOLUTION_DIR / "worker.py", env)
    starter_proc: subprocess.Popen[str] | None = None
    try:
        starter_proc = subprocess.Popen(
            [
                sys.executable,
                str(SOLUTION_DIR / "starter.py"),
                "hyperion-ai",
                "--workflow-id",
                workflow_id,
                "--approval-timeout",
                "60",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        _poll_approval_status(
            SOLUTION_DIR,
            workflow_id,
            env,
            expected_status="PENDING_LEGAL_REVIEW",
        )

        reject = subprocess.run(
            [
                sys.executable,
                str(SOLUTION_DIR / "approve.py"),
                "reject",
                workflow_id,
                "--reviewer",
                "legal-risk@vendorgate.io",
                "--notes",
                "Uncapped liability is unacceptable",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert reject.returncode == 0, f"approve.py reject failed:\n{reject.stdout}\n{reject.stderr}"

        starter_out, starter_err = starter_proc.communicate(timeout=30)
        assert starter_proc.returncode == 0, f"starter failed:\n{starter_out}\n{starter_err}"

        marker = "=== Structured OnboardingDecision ==="
        decision = json.loads(starter_out.split(marker, 1)[1].strip())
        assert decision["vendor_id"] == "hyperion-ai"
        assert decision["status"] == "rejected"
        assert decision["po_number"] is None
        assert decision["erp_record_id"] is None

        audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        assert audit["total_provisions"] == 0
    finally:
        _stop_process(worker)
        if starter_proc is not None:
            _stop_process(starter_proc)


def test_solution_onboards_standard_vendor_acme_cloud_without_legal_pause(
    erp_url: str,
    fake_llm: FakeLLMServer,
    temporal_address: str,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address=temporal_address,
        llm_base_url=fake_llm.base_url,
    )
    workflow_id = "ch05-standard-acme-cloud"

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
        assert starter.returncode == 0, f"starter failed:\n{starter.stdout}\n{starter.stderr}"

        marker = "=== Structured OnboardingDecision ==="
        decision = json.loads(starter.stdout.split(marker, 1)[1].strip())
        assert decision["vendor_id"] == "acme-cloud"
        assert decision["status"] == "approved"
        assert decision["po_number"] == "PO-ACME-CLOUD-0001"
        assert decision["erp_record_id"] == "ERP-ACME-CLOUD-0001"

        audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
        assert audit["vendors"]["acme-cloud"]["provision_count"] == 1
    finally:
        _stop_process(worker)


