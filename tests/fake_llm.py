"""Test-only deterministic OpenAI-compatible HTTP server (OPENAI_BASE_URL seam).

Scripts realistic multi-turn tool calls and structured outputs for all three
VendorGate personas (acme-cloud, shadow-data, hyperion-ai) without live LLM keys
or external network calls.
"""

from __future__ import annotations

from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import threading
import time
from typing import Any
import uuid

KNOWN_VENDORS = ("acme-cloud", "shadow-data", "hyperion-ai")


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return ""


def _detect_vendor_id(messages: list[dict[str, Any]]) -> str:
    # 1. Prefer exact match against known vendor personas in user messages first, then system
    for role in ("user", "system"):
        for msg in reversed(messages):
            if msg.get("role") == role:
                text = _extract_text(msg.get("content", ""))
                for vendor_id in KNOWN_VENDORS:
                    if vendor_id in text:
                        return vendor_id
    # 2. Fallback: look for an explicit slug-like vendor ID in user messages only
    for msg in reversed(messages):
        if msg.get("role") == "user":
            text = _extract_text(msg.get("content", ""))
            match = re.search(r"\bvendor[_\s:]+([a-z0-9]+-[a-z0-9-]+)\b", text, re.IGNORECASE)
            if match:
                return match.group(1).lower()
    return "acme-cloud"


def _extract_tool_history(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Return mapping of tool_name -> last parsed JSON (or raw string) tool result."""
    id_to_name: dict[str, str] = {}
    results: dict[str, Any] = {}

    for msg in messages:
        role = msg.get("role")
        if role == "assistant":
            for tc in msg.get("tool_calls") or []:
                tc_id = tc.get("id")
                fn = tc.get("function") or {}
                name = fn.get("name")
                if tc_id and name:
                    id_to_name[tc_id] = name
        elif role == "tool":
            tc_id = msg.get("tool_call_id")
            name = msg.get("name") or (id_to_name.get(tc_id) if tc_id else None)
            if not name:
                continue
            raw = _extract_text(msg.get("content", ""))
            try:
                results[name] = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                results[name] = raw

    return results


def _find_tool(tools: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    for tool in tools:
        fn = tool.get("function") or {}
        if fn.get("name") == name:
            return fn
    return None


def _find_final_result_tool(tools: list[dict[str, Any]]) -> dict[str, Any] | None:
    for tool in tools:
        fn = tool.get("function") or {}
        name = str(fn.get("name", ""))
        if name == "final_result" or name.startswith("final_result_"):
            return fn
    return None


def _build_structured_payload(
    schema_fn: dict[str, Any],
    *,
    vendor_id: str,
    status: str,
    po_number: str | None,
    erp_record_id: str | None,
    summary: str,
    requires_legal_review: bool,
) -> dict[str, Any]:
    params = schema_fn.get("parameters") or {}
    props = params.get("properties") or {}
    candidates: dict[str, Any] = {
        "vendor_id": vendor_id,
        "status": status,
        "approved": status == "approved",
        "po_number": po_number,
        "erp_record_id": erp_record_id,
        "summary": summary,
        "reason": summary,
        "requires_legal_review": requires_legal_review,
    }
    if not props:
        return candidates
    return {key: candidates[key] for key in props if key in candidates}


def default_vendor_script(payload: dict[str, Any]) -> dict[str, Any]:
    """Deterministic multi-turn onboarding script for all three vendor personas."""
    messages = payload.get("messages") or []
    tools = payload.get("tools") or []
    vendor_id = _detect_vendor_id(messages)
    history = _extract_tool_history(messages)

    available = {
        str((t.get("function") or {}).get("name", ""))
        for t in tools
    }

    # Step 1: Compliance check
    if "check_vendor_compliance" in available and "check_vendor_compliance" not in history:
        return {
            "tool_call": ("check_vendor_compliance", {"vendor_id": vendor_id}),
        }

    # Step 2: Contract review
    if "review_contract" in available and "review_contract" not in history:
        return {
            "tool_call": ("review_contract", {"vendor_id": vendor_id}),
        }

    contract_res = history.get("review_contract")
    requires_legal = isinstance(contract_res, dict) and bool(
        contract_res.get("requires_legal_review")
    )

    # Step 3: Legal approval gate (when contract requires review AND tool is registered)
    if (
        requires_legal
        and "request_legal_approval" in available
        and "request_legal_approval" not in history
    ):
        clauses = contract_res.get("non_standard_clauses") or []
        clause_summary = (
            clauses[0].get("summary", "Non-standard liability clause")
            if clauses and isinstance(clauses[0], dict)
            else "Non-standard liability clause"
        )
        return {
            "tool_call": (
                "request_legal_approval",
                {"vendor_id": vendor_id, "clause_summary": clause_summary},
            ),
        }

    # If legal approval was requested and NOT approved -> finalize without provisioning
    legal_res = history.get("request_legal_approval")
    if legal_res is not None:
        approved = False
        timed_out = False
        if isinstance(legal_res, dict):
            approved = bool(legal_res.get("approved"))
            timed_out = bool(legal_res.get("timed_out")) or str(
                legal_res.get("status", "")
            ).lower() in ("expired", "escalated", "timed_out")
        elif isinstance(legal_res, str):
            lower = legal_res.lower()
            approved = "approved" in lower and "not approved" not in lower and "rejected" not in lower
            timed_out = "expired" in lower or "timeout" in lower or "escalated" in lower

        if not approved:
            status = "escalated" if timed_out else "rejected"
            summary = (
                f"Legal approval timed out and escalated for {vendor_id}."
                if timed_out
                else f"Legal counsel rejected onboarding for {vendor_id}."
            )
            final_fn = _find_final_result_tool(tools)
            if final_fn is not None:
                return {
                    "tool_call": (
                        final_fn["name"],
                        _build_structured_payload(
                            final_fn,
                            vendor_id=vendor_id,
                            status=status,
                            po_number=None,
                            erp_record_id=None,
                            summary=summary,
                            requires_legal_review=True,
                        ),
                    )
                }
            return {"content": summary}

    # Step 4: Provision vendor
    if "provision_vendor" in available and "provision_vendor" not in history:
        return {
            "tool_call": ("provision_vendor", {"vendor_id": vendor_id}),
        }

    prov_res = history.get("provision_vendor")
    po_number = (
        prov_res.get("po_number")
        if isinstance(prov_res, dict) and prov_res.get("po_number")
        else f"PO-{vendor_id.upper()}-0001"
    )

    # Step 5: ERP sync
    if "sync_to_erp" in available and "sync_to_erp" not in history:
        return {
            "tool_call": (
                "sync_to_erp",
                {"vendor_id": vendor_id, "po_number": po_number},
            ),
        }

    # Step 6: Final response (structured output or plain text)
    sync_res = history.get("sync_to_erp")
    erp_record_id: str | None = None
    status = "approved"
    summary = f"Vendor {vendor_id} successfully vetted, provisioned ({po_number}), and synced to ERP."

    if isinstance(sync_res, dict):
        if (
            sync_res.get("http_status") == 403
            or sync_res.get("status") == "rejected"
            or sync_res.get("error") == "POLICY_DENIED"
        ):
            status = "rejected"
            summary = f"Vendor {vendor_id} rejected by ERP compliance policy (HTTP 403)."
        else:
            erp_record_id = sync_res.get("erp_record_id")
    elif isinstance(sync_res, str) and ("403" in sync_res or "POLICY_DENIED" in sync_res):
        status = "rejected"
        summary = f"Vendor {vendor_id} rejected by ERP compliance policy (HTTP 403)."

    final_fn = _find_final_result_tool(tools)
    if final_fn is not None:
        return {
            "tool_call": (
                final_fn["name"],
                _build_structured_payload(
                    final_fn,
                    vendor_id=vendor_id,
                    status=status,
                    po_number=po_number if status == "approved" else None,
                    erp_record_id=erp_record_id,
                    summary=summary,
                    requires_legal_review=requires_legal,
                ),
            )
        }

    return {"content": summary}


def _make_completion_response(model: str, decision: dict[str, Any]) -> dict[str, Any]:
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())

    if "tool_call" in decision:
        tool_name, tool_args = decision["tool_call"]
        call_id = f"call_{uuid.uuid4().hex[:12]}"
        message: dict[str, Any] = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "arguments": json.dumps(tool_args),
                    },
                }
            ],
        }
        finish_reason = "tool_calls"
    else:
        message = {
            "role": "assistant",
            "content": str(decision.get("content", "")),
        }
        finish_reason = "stop"

    return {
        "id": completion_id,
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 40,
            "total_tokens": 160,
        },
    }


def _make_sse_chunks(model: str, decision: dict[str, Any]) -> list[str]:
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    chunks: list[dict[str, Any]] = []

    if "tool_call" in decision:
        tool_name, tool_args = decision["tool_call"]
        call_id = f"call_{uuid.uuid4().hex[:12]}"
        chunks.append(
            {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": call_id,
                                    "type": "function",
                                    "function": {
                                        "name": tool_name,
                                        "arguments": json.dumps(tool_args),
                                    },
                                }
                            ],
                        },
                        "finish_reason": None,
                    }
                ],
            }
        )
        chunks.append(
            {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
            }
        )
    else:
        content = str(decision.get("content", ""))
        chunks.append(
            {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": content},
                        "finish_reason": None,
                    }
                ],
            }
        )
        chunks.append(
            {
                "id": completion_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
        )

    lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    lines.append("data: [DONE]\n\n")
    return lines


def _gemini_to_openai_payload(payload: dict[str, Any], model: str) -> dict[str, Any]:
    """Translate a native Google GenAI generateContent request into the OpenAI-shaped dict."""
    messages: list[dict[str, Any]] = []
    sys_inst = payload.get("systemInstruction")
    if isinstance(sys_inst, dict):
        sys_text = "".join(
            part.get("text", "") for part in sys_inst.get("parts", []) if isinstance(part, dict)
        )
        if sys_text:
            messages.append({"role": "system", "content": sys_text})

    for content in payload.get("contents", []):
        role = content.get("role", "user")
        parts = content.get("parts", [])
        text_chunks: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for idx, part in enumerate(parts):
            if not isinstance(part, dict):
                continue
            if "text" in part and part["text"]:
                text_chunks.append(str(part["text"]))
            if "functionCall" in part and isinstance(part["functionCall"], dict):
                fc = part["functionCall"]
                tool_calls.append(
                    {
                        "id": fc.get("id") or f"call_gemini_{idx}",
                        "type": "function",
                        "function": {
                            "name": fc.get("name", ""),
                            "arguments": json.dumps(fc.get("args", {})),
                        },
                    }
                )
            if "functionResponse" in part and isinstance(part["functionResponse"], dict):
                fr = part["functionResponse"]
                messages.append(
                    {
                        "role": "tool",
                        "name": fr.get("name", ""),
                        "content": json.dumps(fr.get("response", {})),
                    }
                )
        if tool_calls:
            messages.append({"role": "assistant", "content": None, "tool_calls": tool_calls})
        elif text_chunks:
            mapped_role = "assistant" if role == "model" else "user"
            messages.append({"role": mapped_role, "content": "\n".join(text_chunks)})

    tools: list[dict[str, Any]] = []
    for tool_block in payload.get("tools", []):
        if isinstance(tool_block, dict):
            for decl in tool_block.get("functionDeclarations", []):
                if isinstance(decl, dict):
                    tools.append({"type": "function", "function": {"name": decl.get("name", "")}})

    return {"model": model, "messages": messages, "tools": tools}


def _make_gemini_response(decision: dict[str, Any]) -> dict[str, Any]:
    """Build a native Google GenAI generateContent JSON response."""
    if "tool_call" in decision:
        tool_name, tool_args = decision["tool_call"]
        parts: list[dict[str, Any]] = [
            {
                "functionCall": {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "name": tool_name,
                    "args": tool_args,
                }
            }
        ]
    else:
        parts = [{"text": str(decision.get("content", ""))}]

    return {
        "candidates": [
            {
                "content": {"role": "model", "parts": parts},
                "finishReason": "STOP",
                "index": 0,
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 40,
            "candidatesTokenCount": 20,
            "totalTokenCount": 60,
        },
    }


class FakeLLMServer:
    """Localhost OpenAI-compatible HTTP server for deterministic agent tests."""

    def __init__(
        self,
        *,
        script: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        self._script = script or default_vendor_script
        self._lock = threading.Lock()
        self.requests: list[dict[str, Any]] = []

        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/health":
                    body = json.dumps({"status": "ok"}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self) -> None:  # noqa: N802
                path_only = self.path.split("?", 1)[0]
                is_gemini = (
                    path_only.startswith("/v1beta/models/")
                    and ":generateContent" in path_only
                )
                if path_only not in ("/v1/chat/completions", "/chat/completions") and not is_gemini:
                    self.send_response(404)
                    self.end_headers()
                    return

                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                payload = json.loads(raw.decode("utf-8"))

                with server_ref._lock:
                    server_ref.requests.append(payload)

                if is_gemini:
                    model_part = path_only.split("/v1beta/models/", 1)[1]
                    model = model_part.split(":", 1)[0] or "gemini-4-hydrogen"
                    adapted = _gemini_to_openai_payload(payload, model)
                    decision = server_ref._script(adapted)
                    resp_body = json.dumps(_make_gemini_response(decision)).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(resp_body)))
                    self.end_headers()
                    self.wfile.write(resp_body)
                    return

                model = str(payload.get("model", "gemini-4-hydrogen"))
                decision = server_ref._script(payload)

                if payload.get("stream"):
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    for chunk in _make_sse_chunks(model, decision):
                        self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                    return

                resp_body = json.dumps(_make_completion_response(model, decision)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp_body)))
                self.end_headers()
                self.wfile.write(resp_body)

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://{host}:{self.port}/v1"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def reset(self) -> None:
        with self._lock:
            self.requests.clear()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def __enter__(self) -> FakeLLMServer:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.stop()


def main() -> None:
    """Run FakeLLMServer as a standalone process (used by scripts/smoke-test.sh)."""
    import argparse
    import signal

    parser = argparse.ArgumentParser(description="Run deterministic FakeLLMServer.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18080)
    args = parser.parse_args()

    stop_event = threading.Event()

    def _handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    with FakeLLMServer(host=args.host, port=args.port) as server:
        print(f"FakeLLMServer listening on {server.base_url}", flush=True)
        while not stop_event.is_set():
            stop_event.wait(timeout=0.5)


if __name__ == "__main__":
    main()
