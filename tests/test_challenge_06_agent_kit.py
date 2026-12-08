"""Integration tests for Challenge 06 (Bonus): Temporal Agent Kit & Built-In Web Console."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest
from werkzeug.serving import make_server

from tests.fake_llm import FakeLLMServer
from vendorgate.erp_service import create_app

REPO_ROOT = Path(__file__).resolve().parent.parent
PRACTICE_DIR = REPO_ROOT / "exercises" / "06-agent-kit" / "practice"
SOLUTION_DIR = REPO_ROOT / "exercises" / "06-agent-kit" / "solution"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _clean_env(
    *,
    erp_url: str,
    temporal_address: str,
    llm_base_url: str,
    console_port: int | None = None,
) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    env["OPENAI_BASE_URL"] = llm_base_url
    env["OPENAI_API_KEY"] = "test-key"
    env["LLM_MODEL"] = "gemini-4-hydrogen"
    env["VENDORGATE_URL"] = erp_url
    env["TEMPORAL_ADDRESS"] = temporal_address
    if console_port is not None:
        env["AGENT_CONSOLE_PORT"] = str(console_port)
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


def _wait_for_console(console_url: str, timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{console_url}/api/agents", timeout=2.0)
            if resp.status_code == 200:
                return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(0.25)
    raise AssertionError(f"Agent Kit Console did not become ready at {console_url}: {last_err}")


def _wait_for_pending_approval(
    console_url: str,
    session_id: str,
    expected_tool_name: str,
    timeout: float = 30.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_status: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        resp = httpx.get(f"{console_url}/api/status/{session_id}", timeout=5.0)
        if resp.status_code == 200:
            last_status = resp.json()
            for pending in last_status.get("pending_approvals", []):
                if pending.get("tool_name") == expected_tool_name:
                    return pending
        time.sleep(0.25)
    raise AssertionError(
        f"Timed out waiting for pending approval '{expected_tool_name}' on session {session_id}. "
        f"Last status: {last_status}"
    )


def _wait_for_idle(console_url: str, session_id: str, timeout: float = 30.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_status: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        resp = httpx.get(f"{console_url}/api/status/{session_id}", timeout=5.0)
        if resp.status_code == 200:
            last_status = resp.json()
            if not last_status.get("turn_active") and not last_status.get("pending_approvals"):
                return last_status
        time.sleep(0.25)
    raise AssertionError(
        f"Timed out waiting for session {session_id} to become idle. Last status: {last_status}"
    )


def test_unedited_practice_fails_loudly_with_not_implemented_error(
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    env = _clean_env(
        erp_url=erp_url,
        temporal_address="127.0.0.1:7233",
        llm_base_url=fake_llm.base_url,
    )

    agent_probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                f"import sys; sys.path.insert(0, {str(PRACTICE_DIR)!r}); "
                "import agent; agent.build_vendor_agent()"
            ),
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert agent_probe.returncode != 0
    assert "NotImplementedError" in agent_probe.stderr

    workflow_probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                f"import sys; sys.path.insert(0, {str(PRACTICE_DIR)!r}); "
                "import workflow; workflow.build_approval_policy()"
            ),
        ],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert workflow_probe.returncode != 0
    assert "NotImplementedError" in workflow_probe.stderr

    worker_probe = subprocess.run(
        [sys.executable, str(PRACTICE_DIR / "worker.py")],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert worker_probe.returncode != 0
    assert "NotImplementedError" in worker_probe.stderr


def test_solution_agent_kit_console_auto_approves_safe_tools_gates_destructive_and_provisions_once(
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

    worker = subprocess.Popen(
        [sys.executable, str(SOLUTION_DIR / "worker.py")],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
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
        _wait_for_console(console_url)

        # 1. Bundled Svelte Web Console UI is served at root "/"
        root_resp = httpx.get(f"{console_url}/", timeout=5.0)
        assert root_resp.status_code == 200
        assert "html" in root_resp.headers.get("content-type", "").lower()
        assert "<html" in root_resp.text.lower() or "<!doctype html" in root_resp.text.lower()

        # 2. VendorOnboardingAgent is registered and discoverable via /api/agents
        agents_resp = httpx.get(f"{console_url}/api/agents", timeout=5.0)
        assert agents_resp.status_code == 200
        agents = agents_resp.json()["agents"]
        workflow_types = [a["workflow_type"] for a in agents]
        assert "VendorOnboardingAgent" in workflow_types

        # 3. Create a new Agent Kit session
        session_resp = httpx.post(
            f"{console_url}/api/sessions",
            json={"agent_workflow_type": "VendorOnboardingAgent"},
            timeout=10.0,
        )
        assert session_resp.status_code == 200, session_resp.text
        session_id = session_resp.json()["workflow_id"]

        # 4. Send onboarding prompt for hyperion-ai
        msg_resp = httpx.post(
            f"{console_url}/api/messages",
            json={
                "session_id": session_id,
                "message": "Onboard vendor hyperion-ai",
            },
            timeout=10.0,
        )
        assert msg_resp.status_code == 200, msg_resp.text

        # 5. Safe read-only tools (check_vendor_compliance, review_contract) auto-approve;
        #    destructive provision_vendor pauses with a pending approval card.
        pending_provision = _wait_for_pending_approval(
            console_url,
            session_id,
            "provision_vendor",
        )
        assert pending_provision["tool_name"] == "provision_vendor"
        assert pending_provision["tool_input"]["vendor_id"] == "hyperion-ai"

        # Before approval, zero provisions have occurred in VendorGate ERP
        audit_before = httpx.get(f"{erp_url}/audit", timeout=5.0).json()
        assert audit_before["total_provisions"] == 0

        # 6. Approve provision_vendor via Console API
        approve_prov = httpx.post(
            f"{console_url}/api/approve",
            json={
                "session_id": session_id,
                "tool_id": pending_provision["tool_id"],
                "approved": True,
                "reason": "Legal Counsel approved via Agent Kit Console",
            },
            timeout=10.0,
        )
        assert approve_prov.status_code == 200, approve_prov.text

        # 7. Next destructive tool (sync_to_erp) also pauses for approval
        pending_sync = _wait_for_pending_approval(
            console_url,
            session_id,
            "sync_to_erp",
        )
        assert pending_sync["tool_name"] == "sync_to_erp"
        assert pending_sync["tool_input"]["vendor_id"] == "hyperion-ai"

        approve_sync = httpx.post(
            f"{console_url}/api/approve",
            json={
                "session_id": session_id,
                "tool_id": pending_sync["tool_id"],
                "approved": True,
                "reason": "ERP sync approved via Agent Kit Console",
            },
            timeout=10.0,
        )
        assert approve_sync.status_code == 200, approve_sync.text

        # 8. Session completes cleanly and ERP shows provision_count == 1
        final_status = _wait_for_idle(console_url, session_id)
        assert final_status["turn_active"] is False
        assert final_status["pending_approvals"] == []

        audit_after = httpx.get(f"{erp_url}/audit", timeout=5.0).json()
        assert audit_after["vendors"]["hyperion-ai"]["provision_count"] == 1
        assert audit_after["vendors"]["hyperion-ai"]["erp_sync_successes"] == 1
    finally:
        for proc in (console, worker):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
