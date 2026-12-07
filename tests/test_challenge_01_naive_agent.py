"""End-to-end tests for Challenge 01 (Meet the Naive Agent).

Tests run the unmodified Challenge 01 naive agent against the real VendorGate
Mock ERP HTTP service and the deterministic FakeLLMServer over OPENAI_BASE_URL.
"""

from __future__ import annotations

import os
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
PRACTICE_SCRIPT = REPO_ROOT / "exercises" / "01-naive-agent" / "practice" / "naive_agent.py"
SOLUTION_SCRIPT = REPO_ROOT / "exercises" / "01-naive-agent" / "solution" / "naive_agent.py"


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


def _run_agent(
    script_path: Path,
    *,
    vendor_id: str,
    erp_url: str,
    llm_base_url: str | None,
    llm_api_key: str | None = "test-key",
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL", "LLM_MODEL", "GEMINI_API_KEY"}
    }
    env["VENDORGATE_URL"] = erp_url
    if llm_base_url is not None:
        env["OPENAI_BASE_URL"] = llm_base_url
    if llm_api_key is not None:
        env["OPENAI_API_KEY"] = llm_api_key
    env["LLM_MODEL"] = "gemini-4-hydrogen"
    if extra_env:
        env.update(extra_env)

    return subprocess.run(
        [sys.executable, str(script_path), vendor_id],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.mark.parametrize("script_path", [PRACTICE_SCRIPT, SOLUTION_SCRIPT], ids=["practice", "solution"])
def test_naive_agent_completes_healthy_onboarding_with_single_provision(
    script_path: Path,
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    result = _run_agent(
        script_path,
        vendor_id="acme-cloud",
        erp_url=erp_url,
        llm_base_url=fake_llm.base_url,
    )

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert "acme-cloud" in result.stdout

    audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
    assert audit["total_provisions"] == 1
    assert audit["vendors"]["acme-cloud"]["provision_count"] == 1
    assert audit["vendors"]["acme-cloud"]["erp_sync_successes"] == 1
    assert audit["vendors"]["acme-cloud"]["erp_sync_failures"] == 0
    assert len(fake_llm.requests) >= 4


def test_naive_agent_chaos_crash_and_duplicate_provisioning_on_retry(
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()

    first = _run_agent(
        PRACTICE_SCRIPT,
        vendor_id="acme-cloud",
        erp_url=erp_url,
        llm_base_url=fake_llm.base_url,
    )
    assert first.returncode != 0
    assert "503" in first.stderr or "503" in first.stdout

    llm_calls_after_first = len(fake_llm.requests)
    assert llm_calls_after_first >= 3

    audit_after_first = httpx.get(f"{erp_url}/audit", timeout=5).json()
    assert audit_after_first["vendors"]["acme-cloud"]["provision_count"] == 1
    assert audit_after_first["vendors"]["acme-cloud"]["erp_sync_failures"] == 1

    # Re-running the naive agent starts over from scratch, burning LLM calls again
    # and double-provisioning the vendor / PO budget hold.
    second = _run_agent(
        PRACTICE_SCRIPT,
        vendor_id="acme-cloud",
        erp_url=erp_url,
        llm_base_url=fake_llm.base_url,
    )
    assert second.returncode != 0
    assert "503" in second.stderr or "503" in second.stdout
    assert len(fake_llm.requests) > llm_calls_after_first

    audit_after_second = httpx.get(f"{erp_url}/audit", timeout=5).json()
    vendor_audit = audit_after_second["vendors"]["acme-cloud"]
    assert vendor_audit["provision_count"] == 2
    assert vendor_audit["total_budget_reserved_usd"] == 96000
    assert vendor_audit["erp_sync_failures"] == 2
    assert vendor_audit["erp_sync_successes"] == 0


def test_naive_agent_fails_loudly_without_llm_credentials(erp_url: str) -> None:
    result = _run_agent(
        PRACTICE_SCRIPT,
        vendor_id="acme-cloud",
        erp_url=erp_url,
        llm_base_url=None,
        llm_api_key=None,
    )

    assert result.returncode != 0
    combined = f"{result.stdout}\n{result.stderr}"
    assert "OPENAI_BASE_URL" in combined or "GEMINI_API_KEY" in combined
