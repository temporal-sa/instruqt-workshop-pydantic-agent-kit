"""End-to-end HTTP integration tests across FakeLLMServer, build_model(), and VendorGate ERP.

Drives real HTTP requests with zero external network calls or live API keys.
"""

from __future__ import annotations

import json
import threading
from typing import Literal

import httpx
from openai import OpenAI
from pydantic import BaseModel
from pydantic_ai import Agent
import pytest
from werkzeug.serving import make_server

from tests.fake_llm import FakeLLMServer
from vendorgate.erp_service import create_app
from vendorgate.model_factory import build_model


class LiveERPServer:
    """Runs the real VendorGate Flask app on an ephemeral localhost port."""

    def __init__(self) -> None:
        self._app = create_app(delay_seconds=0.0)
        self._server = make_server("127.0.0.1", 0, self._app, threaded=True)
        self.port = self._server.server_port
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> LiveERPServer:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._thread.join(timeout=5)


class OnboardingDecision(BaseModel):
    vendor_id: str
    status: Literal["approved", "rejected", "escalated"]
    po_number: str | None = None
    erp_record_id: str | None = None
    summary: str


@pytest.fixture()
def erp_url():
    with LiveERPServer() as server:
        yield server.base_url


@pytest.fixture()
def fake_llm():
    with FakeLLMServer() as server:
        yield server


def test_raw_openai_client_drives_vendorgate_erp_over_http(erp_url: str, fake_llm: FakeLLMServer):
    """Verifies Challenge 01's raw openai.OpenAI while-loop seam over real HTTP."""
    client = OpenAI(base_url=fake_llm.base_url, api_key="test-key")
    tools = [
        {
            "type": "function",
            "function": {
                "name": "check_vendor_compliance",
                "parameters": {"type": "object", "properties": {"vendor_id": {"type": "string"}}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "review_contract",
                "parameters": {"type": "object", "properties": {"vendor_id": {"type": "string"}}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "provision_vendor",
                "parameters": {"type": "object", "properties": {"vendor_id": {"type": "string"}}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "sync_to_erp",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "vendor_id": {"type": "string"},
                        "po_number": {"type": "string"},
                    },
                },
            },
        },
    ]

    messages: list[dict] = [
        {"role": "user", "content": "Onboard vendor acme-cloud and sync to ERP."}
    ]

    final_text = ""
    with httpx.Client(base_url=erp_url) as http:
        for _ in range(10):
            response = client.chat.completions.create(
                model="gemini-4-hydrogen",
                messages=messages,
                tools=tools,
            )
            msg = response.choices[0].message
            if not msg.tool_calls:
                final_text = msg.content or ""
                break

            messages.append(msg.model_dump(exclude_none=True))
            for tc in msg.tool_calls:
                args = json.loads(tc.function.arguments)
                vid = args["vendor_id"]
                if tc.function.name == "check_vendor_compliance":
                    result = http.get(f"/vendors/{vid}/compliance").json()
                elif tc.function.name == "review_contract":
                    result = http.get(f"/vendors/{vid}/contract").json()
                elif tc.function.name == "provision_vendor":
                    result = http.post(f"/vendors/{vid}/provision", json={}).json()
                elif tc.function.name == "sync_to_erp":
                    result = http.post(
                        "/erp/sync",
                        json={"vendor_id": vid, "po_number": args.get("po_number", "")},
                    ).json()
                else:
                    raise AssertionError(f"Unexpected tool: {tc.function.name}")

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result),
                    }
                )

        audit = http.get("/audit").json()

    assert "acme-cloud" in final_text
    assert audit["vendors"]["acme-cloud"]["provision_count"] == 1
    assert audit["vendors"]["acme-cloud"]["erp_sync_successes"] == 1
    assert len(fake_llm.requests) == 5


@pytest.mark.asyncio
async def test_pydantic_ai_agent_drives_all_three_personas_over_http(
    erp_url: str, fake_llm: FakeLLMServer
):
    """Verifies build_model() + Pydantic AI Agent + structured output for all 3 personas."""
    model = build_model(
        {
            "OPENAI_BASE_URL": fake_llm.base_url,
            "OPENAI_API_KEY": "test-key",
            "LLM_MODEL": "gemini-4-hydrogen",
        }
    )

    legal_decision = {"approved": False}

    agent = Agent(
        model,
        output_type=OnboardingDecision,
        system_prompt="You are a vendor onboarding specialist.",
    )

    @agent.tool_plain
    def check_vendor_compliance(vendor_id: str) -> dict:
        return httpx.get(f"{erp_url}/vendors/{vendor_id}/compliance").json()

    @agent.tool_plain
    def review_contract(vendor_id: str) -> dict:
        return httpx.get(f"{erp_url}/vendors/{vendor_id}/contract").json()

    @agent.tool_plain
    def request_legal_approval(vendor_id: str, clause_summary: str) -> dict:
        return {
            "vendor_id": vendor_id,
            "approved": legal_decision["approved"],
            "reviewer": "legal-counsel@company.com",
            "reason": "Approved with addendum" if legal_decision["approved"] else "Rejected uncapped liability",
        }

    @agent.tool_plain
    def provision_vendor(vendor_id: str) -> dict:
        return httpx.post(f"{erp_url}/vendors/{vendor_id}/provision", json={}).json()

    @agent.tool_plain
    def sync_to_erp(vendor_id: str, po_number: str) -> dict:
        resp = httpx.post(
            f"{erp_url}/erp/sync",
            json={"vendor_id": vendor_id, "po_number": po_number},
        )
        return {"http_status": resp.status_code, **resp.json()}

    # 1) Standard compliant vendor: acme-cloud
    acme_res = await agent.run("Please onboard vendor acme-cloud.")
    assert acme_res.output.vendor_id == "acme-cloud"
    assert acme_res.output.status == "approved"
    assert acme_res.output.po_number == "PO-ACME-CLOUD-0001"
    assert acme_res.output.erp_record_id == "ERP-ACME-CLOUD-0001"

    # 2) Prohibited vendor: shadow-data (hits HTTP 403 on ERP sync -> rejected)
    shadow_res = await agent.run("Please onboard vendor shadow-data.")
    assert shadow_res.output.vendor_id == "shadow-data"
    assert shadow_res.output.status == "rejected"

    # 3) Non-standard contract vendor: hyperion-ai (rejected by Legal -> zero provisions)
    legal_decision["approved"] = False
    hyperion_rej = await agent.run("Please onboard vendor hyperion-ai.")
    assert hyperion_rej.output.vendor_id == "hyperion-ai"
    assert hyperion_rej.output.status == "rejected"
    audit_before = httpx.get(f"{erp_url}/audit").json()
    assert "hyperion-ai" not in audit_before["vendors"]

    # 4) Non-standard contract vendor: hyperion-ai (approved by Legal -> provisioned & synced)
    legal_decision["approved"] = True
    hyperion_ok = await agent.run("Please onboard vendor hyperion-ai.")
    assert hyperion_ok.output.vendor_id == "hyperion-ai"
    assert hyperion_ok.output.status == "approved"
    audit_after = httpx.get(f"{erp_url}/audit").json()
    assert audit_after["vendors"]["hyperion-ai"]["provision_count"] == 1
    assert audit_after["vendors"]["hyperion-ai"]["erp_sync_successes"] == 1


def test_fake_llm_supports_sse_streaming(fake_llm: FakeLLMServer):
    """Verifies OpenAI SSE streaming responses for Agent Kit / streaming clients."""
    client = OpenAI(base_url=fake_llm.base_url, api_key="test-key")
    stream = client.chat.completions.create(
        model="gemini-4-hydrogen",
        messages=[{"role": "user", "content": "Onboard vendor acme-cloud."}],
        stream=True,
    )
    chunks = list(stream)
    content = "".join(
        delta.content
        for chunk in chunks
        if chunk.choices
        for delta in [chunk.choices[0].delta]
        if delta.content
    )
    assert "acme-cloud" in content
