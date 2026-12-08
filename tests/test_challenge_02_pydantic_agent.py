"""End-to-end tests for Challenge 02 (Adopt Pydantic AI — Still Fragile).

Tests drive exercises/02-pydantic-ai/{practice,solution}/agent.py against the
real VendorGate Mock ERP HTTP service and deterministic FakeLLMServer over the
OPENAI_BASE_URL seam.
"""

from __future__ import annotations

import importlib.util
import json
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
PRACTICE_SCRIPT = REPO_ROOT / "exercises" / "02-pydantic-ai" / "practice" / "agent.py"
SOLUTION_SCRIPT = REPO_ROOT / "exercises" / "02-pydantic-ai" / "solution" / "agent.py"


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


def test_unedited_practice_starts_from_ch01_naive_agent_with_todos(
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    practice_src = PRACTICE_SCRIPT.read_text(encoding="utf-8")
    assert "TODO 1" in practice_src
    assert "@agent.tool_plain" in practice_src

    result = _run_agent(
        PRACTICE_SCRIPT,
        vendor_id="acme-cloud",
        erp_url=erp_url,
        llm_base_url=fake_llm.base_url,
    )

    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    assert "VendorGate Naive Agent" in result.stdout
    assert "=== Structured OnboardingDecision ===" not in result.stdout


def test_solution_happy_path_returns_typed_decision_and_single_provision(
    erp_url: str,
    fake_llm: FakeLLMServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = _run_agent(
        SOLUTION_SCRIPT,
        vendor_id="acme-cloud",
        erp_url=erp_url,
        llm_base_url=fake_llm.base_url,
    )
    assert result.returncode == 0, f"stderr:\n{result.stderr}\nstdout:\n{result.stdout}"

    # Extract the structured OnboardingDecision JSON printed by the CLI
    marker = "=== Structured OnboardingDecision ==="
    assert marker in result.stdout
    json_payload = result.stdout.split(marker, 1)[1].strip()
    parsed = json.loads(json_payload)
    assert parsed["vendor_id"] == "acme-cloud"
    assert parsed["status"] == "approved"
    assert parsed["po_number"] == "PO-ACME-CLOUD-0001"
    assert parsed["erp_record_id"] == "ERP-ACME-CLOUD-0001"
    assert parsed["summary"]

    audit = httpx.get(f"{erp_url}/audit", timeout=5).json()
    assert audit["total_provisions"] == 1
    assert audit["vendors"]["acme-cloud"]["provision_count"] == 1
    assert audit["vendors"]["acme-cloud"]["erp_sync_successes"] == 1
    assert audit["vendors"]["acme-cloud"]["erp_sync_failures"] == 0

    # Also verify Python API seam returns a typed Pydantic OnboardingDecision
    httpx.post(f"{erp_url}/audit/reset", timeout=5).raise_for_status()
    monkeypatch.setenv("VENDORGATE_URL", erp_url)
    monkeypatch.setenv("OPENAI_BASE_URL", fake_llm.base_url)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "gemini-4-hydrogen")

    spec = importlib.util.spec_from_file_location("ch02_solution_agent", SOLUTION_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

    import asyncio

    decision = asyncio.run(module.run_onboarding("acme-cloud"))
    assert isinstance(decision, module.OnboardingDecision)
    assert decision.vendor_id == "acme-cloud"
    assert decision.status == "approved"
    assert decision.po_number == "PO-ACME-CLOUD-0001"
    assert decision.erp_record_id == "ERP-ACME-CLOUD-0001"


def test_solution_chaos_crash_and_retry_double_provisions(
    erp_url: str,
    fake_llm: FakeLLMServer,
) -> None:
    httpx.post(f"{erp_url}/chaos/on", timeout=5).raise_for_status()

    first = _run_agent(
        SOLUTION_SCRIPT,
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

    # Re-running the Pydantic AI agent starts from scratch: re-runs LLM calls
    # and double-provisions the vendor account and PO budget hold.
    second = _run_agent(
        SOLUTION_SCRIPT,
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
