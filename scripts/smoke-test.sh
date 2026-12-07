#!/bin/bash
# Unified end-to-end smoke test for the 6-challenge VendorGate workshop.
#
# Runs Challenges 01 through 06 sequentially against a single ephemeral
# `temporal server start-dev`, real VendorGate Mock ERP, real Python workers
# (including real SIGKILL + restarts mid-retry in Challenge 03 and mid-HITL
# pause in Challenge 05), and every Instruqt setup/solve/check script on an
# isolated temporary copy so repository `practice/` files are never mutated.
#
# Modes:
#   Default (deterministic): starts tests/fake_llm.py (zero live LLM keys required)
#   --live-llm:              skips FakeLLMServer and routes unmodified requests to
#                            configured live Gemini Neon (OPENAI_BASE_URL +
#                            OPENAI_API_KEY, or GEMINI_API_KEY).
#
# Usage:
#   ./scripts/smoke-test.sh [--live-llm]
set -euo pipefail

LIVE_LLM=0

usage() {
    cat <<'EOF'
Usage: ./scripts/smoke-test.sh [--live-llm]

Options:
  --live-llm   Skip FakeLLMServer and run against live Gemini Neon using
               OPENAI_BASE_URL + OPENAI_API_KEY (LiteLLM) or GEMINI_API_KEY.
  -h, --help   Show this help message.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --live-llm)
            LIVE_LLM=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

# Fail fast in --live-llm mode when credentials are missing or half-configured
if [ "${LIVE_LLM}" -eq 1 ]; then
    has_openai_url="${OPENAI_BASE_URL:-}"
    has_openai_key="${OPENAI_API_KEY:-}"
    has_gemini_key="${GEMINI_API_KEY:-}"

    if [ -n "${has_openai_url}" ] && [ -z "${has_openai_key}" ]; then
        echo "ERROR: --live-llm requires OPENAI_API_KEY when OPENAI_BASE_URL is set." >&2
        echo "Export OPENAI_API_KEY (and optionally LLM_MODEL=gemini-neon) and retry." >&2
        exit 1
    fi
    if [ -n "${has_openai_key}" ] && [ -z "${has_openai_url}" ]; then
        echo "ERROR: --live-llm requires OPENAI_BASE_URL when OPENAI_API_KEY is set." >&2
        echo "Export OPENAI_BASE_URL (e.g. your LiteLLM /v1 endpoint) and retry." >&2
        exit 1
    fi
    if [ -z "${has_openai_url}" ] && [ -z "${has_gemini_key}" ]; then
        cat >&2 <<'EOF'
ERROR: --live-llm requires live LLM credentials, but none are configured.

Configure one of:
  1) LiteLLM / Gemini Neon (Instruqt default):
       export OPENAI_BASE_URL="https://your-litellm-gateway/v1"
       export OPENAI_API_KEY="sk-..."
       export LLM_MODEL="gemini-neon"
  2) Direct Google Gemini:
       export GEMINI_API_KEY="AIza..."
       export LLM_MODEL="gemini-2.5-flash"
EOF
        exit 1
    fi
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
START_TS="$(date +%s)"

for bin in temporal jq curl uv; do
    if ! command -v "${bin}" >/dev/null 2>&1; then
        echo "ERROR: Required CLI '${bin}' not found in PATH." >&2
        exit 1
    fi
done

# Resolve the uv-managed Python 3.13 interpreter once
PYTHON_BIN="$(cd "${REPO_ROOT}" && uv run --python 3.13 python -c 'import sys; print(sys.executable)')"
export PYTHON_BIN

# Allocate 5 free ephemeral localhost ports
read -r TEMPORAL_GRPC_PORT TEMPORAL_UI_PORT ERP_PORT CONSOLE_PORT FAKE_LLM_PORT <<< "$(
    "${PYTHON_BIN}" -c '
import socket
socks = []
ports = []
for _ in range(5):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    ports.append(str(s.getsockname()[1]))
    socks.append(s)
for s in socks:
    s.close()
print(" ".join(ports))
'
)"

TMP_ROOT="$(mktemp -d)"
TMP_WORKSHOP="${TMP_ROOT}/workshop"
TMP_LOGS="${TMP_ROOT}/logs"
mkdir -p "${TMP_WORKSHOP}" "${TMP_LOGS}"

temporal_pid=""
erp_pid=""
fake_llm_pid=""

cleanup() {
    local exit_code=$?
    for pid in "${fake_llm_pid}" "${erp_pid}" "${temporal_pid}"; do
        if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
            kill "${pid}" 2>/dev/null || true
            wait "${pid}" 2>/dev/null || true
        fi
    done
    if [ "${exit_code}" -ne 0 ]; then
        echo "--- Smoke test failed; dumping service logs ---" >&2
        for log in "${TMP_LOGS}"/*.log; do
            [ -f "${log}" ] || continue
            echo "=== ${log} ===" >&2
            tail -n 40 "${log}" >&2 || true
        done
    fi
    rm -rf "${TMP_ROOT}"
}
trap cleanup EXIT

# Stage an isolated copy of the workshop so repo practice/ files are NEVER mutated
for item in pyproject.toml uv.lock .python-version vendorgate exercises; do
    cp -R "${REPO_ROOT}/${item}" "${TMP_WORKSHOP}/"
done

export WORKSHOP_DIR="${TMP_WORKSHOP}"
export PYTHONPATH="${TMP_WORKSHOP}"
export TEMPORAL_ADDRESS="127.0.0.1:${TEMPORAL_GRPC_PORT}"
export VENDORGATE_PORT="${ERP_PORT}"
export VENDORGATE_URL="http://127.0.0.1:${ERP_PORT}"
export VENDORGATE_DELAY_SECONDS="0"
export AGENT_CONSOLE_PORT="${CONSOLE_PORT}"
export AGENT_CONSOLE_URL="http://127.0.0.1:${CONSOLE_PORT}"

if [ "${LIVE_LLM}" -eq 0 ]; then
    echo "==> Mode: Deterministic (FakeLLMServer on port ${FAKE_LLM_PORT})"
    unset GEMINI_API_KEY OPENAI_MODEL || true
    PYTHONPATH="${REPO_ROOT}" "${PYTHON_BIN}" -m tests.fake_llm \
        --host 127.0.0.1 --port "${FAKE_LLM_PORT}" \
        >"${TMP_LOGS}/fake-llm.log" 2>&1 &
    fake_llm_pid=$!

    for _ in $(seq 1 40); do
        if curl -sf "http://127.0.0.1:${FAKE_LLM_PORT}/health" >/dev/null 2>&1; then
            break
        fi
        sleep 0.2
    done
    if ! curl -sf "http://127.0.0.1:${FAKE_LLM_PORT}/health" >/dev/null 2>&1; then
        echo "ERROR: FakeLLMServer failed to start on port ${FAKE_LLM_PORT}" >&2
        exit 1
    fi

    export OPENAI_BASE_URL="http://127.0.0.1:${FAKE_LLM_PORT}/v1"
    export OPENAI_API_KEY="smoke-test-key"
    export LLM_MODEL="gemini-neon"
else
    echo "==> Mode: LIVE LLM pre-flight (${LLM_MODEL:-${OPENAI_MODEL:-default}})"
fi

# 1. Start single ephemeral Temporal dev server
echo "==> Starting ephemeral Temporal dev server (${TEMPORAL_ADDRESS})..."
temporal server start-dev \
    --ip 127.0.0.1 \
    --port "${TEMPORAL_GRPC_PORT}" \
    --ui-port "${TEMPORAL_UI_PORT}" \
    --log-level error \
    >"${TMP_LOGS}/temporal.log" 2>&1 &
temporal_pid=$!

for _ in $(seq 1 60); do
    if temporal operator cluster health --address "${TEMPORAL_ADDRESS}" >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
if ! temporal operator cluster health --address "${TEMPORAL_ADDRESS}" >/dev/null 2>&1; then
    echo "ERROR: Temporal dev server did not become healthy at ${TEMPORAL_ADDRESS}" >&2
    exit 1
fi

# 2. Start single real VendorGate Mock ERP service
echo "==> Starting VendorGate Mock ERP (${VENDORGATE_URL})..."
"${PYTHON_BIN}" -m vendorgate.erp_service \
    >"${TMP_LOGS}/erp.log" 2>&1 &
erp_pid=$!

for _ in $(seq 1 40); do
    if curl -sf "${VENDORGATE_URL}/health" >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
if ! curl -sf "${VENDORGATE_URL}/health" >/dev/null 2>&1; then
    echo "ERROR: VendorGate Mock ERP did not become healthy at ${VENDORGATE_URL}" >&2
    exit 1
fi

# 3. Challenge 01: Meet the Naive Agent
echo "==> [Challenge 01] Meet the Naive Agent"
bash "${REPO_ROOT}/instruqt/01-meet-the-naive-agent/setup-workstation"
bash "${REPO_ROOT}/instruqt/01-meet-the-naive-agent/solve-workstation"
(
    cd "${WORKSHOP_DIR}"
    "${PYTHON_BIN}" exercises/01-naive-agent/practice/naive_agent.py acme-cloud >/dev/null
)
curl -sf "${VENDORGATE_URL}/audit" | jq -e '.vendors["acme-cloud"].provision_count == 1 and .vendors["acme-cloud"].erp_sync_successes == 1' >/dev/null
bash "${REPO_ROOT}/instruqt/01-meet-the-naive-agent/check-workstation"

# 4. Challenge 02: Adopt Pydantic AI
echo "==> [Challenge 02] Adopt Pydantic AI"
bash "${REPO_ROOT}/instruqt/02-adopt-pydantic-ai/setup-workstation"
bash "${REPO_ROOT}/instruqt/02-adopt-pydantic-ai/solve-workstation"
bash "${REPO_ROOT}/instruqt/02-adopt-pydantic-ai/check-workstation"

# 5. Challenge 03: Make the Agent Durable (real SIGKILL + restart mid-retry)
echo "==> [Challenge 03] Make the Agent Durable (chaos + SIGKILL worker restart)"
bash "${REPO_ROOT}/instruqt/03-make-agent-durable/setup-workstation"
bash "${REPO_ROOT}/instruqt/03-make-agent-durable/solve-workstation"
bash "${REPO_ROOT}/instruqt/03-make-agent-durable/check-workstation"

# 6. Challenge 04: Deterministic Guardrails & Retries
echo "==> [Challenge 04] Deterministic Guardrails & Retries"
bash "${REPO_ROOT}/instruqt/04-deterministic-guardrails/setup-workstation"
bash "${REPO_ROOT}/instruqt/04-deterministic-guardrails/solve-workstation"
bash "${REPO_ROOT}/instruqt/04-deterministic-guardrails/check-workstation"

# 7. Challenge 05: Human-in-the-Loop Legal Approval (real SIGKILL mid-HITL pause + timeout)
echo "==> [Challenge 05] Human-in-the-Loop Legal Approval (SIGKILL mid-pause + timeout)"
bash "${REPO_ROOT}/instruqt/05-human-in-the-loop-approval/setup-workstation"
bash "${REPO_ROOT}/instruqt/05-human-in-the-loop-approval/solve-workstation"
bash "${REPO_ROOT}/instruqt/05-human-in-the-loop-approval/check-workstation"

# 8. Challenge 06 (Bonus): Temporal Agent Kit & Built-In Web Console
echo "==> [Challenge 06] Bonus — Temporal Agent Kit & Web Console"
bash "${REPO_ROOT}/instruqt/06-bonus-agent-kit-console/setup-workstation"
bash "${REPO_ROOT}/instruqt/06-bonus-agent-kit-console/solve-workstation"
bash "${REPO_ROOT}/instruqt/06-bonus-agent-kit-console/check-workstation"

# Strict verification for Challenge 06 in smoke test (since check-workstation is intentionally lenient)
ch06_wf_count="$(temporal workflow list --address "${TEMPORAL_ADDRESS}" -o json | jq '[.[] | select(.type.name == "VendorOnboardingAgent")] | length')"
if [ "${ch06_wf_count}" -lt 1 ]; then
    echo "ERROR: Expected at least one VendorOnboardingAgent workflow in Temporal after Challenge 06 solve." >&2
    exit 1
fi
curl -sf "${VENDORGATE_URL}/audit" | jq -e '.vendors["hyperion-ai"].provision_count == 1 and .vendors["hyperion-ai"].erp_sync_successes >= 1' >/dev/null

ELAPSED="$(( $(date +%s) - START_TS ))"
echo ""
echo "PASS: All 6 challenges verified end-to-end in ${ELAPSED}s."
