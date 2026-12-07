#!/usr/bin/env bash
# Simulate the real Instruqt container runtime locally using Docker.
#
# What this catches that host-local pytest/smoke tests cannot:
#   1. Builds instruqt/Dockerfile (linux/amd64) from the real repo root.
#   2. Simulates Instruqt's host bootstrap OVERWRITING /root/.bashrc at boot time
#      and spawning terminals from /root (not /root/workshop).
#   3. Runs instruqt/track_scripts/setup-workstation with a stub secret-broker
#      that writes /root/.litellm-env pointing at an in-container FakeLLMServer.
#   4. Opens the exact tmux sessions (server, erp, worker, cli) from cwd=/root
#      and verifies every pane starts in /root/workshop with LiteLLM env loaded.
#   5. Runs the exact Challenge 01 learner commands inside the tmux panes
#      (ERP service, Temporal dev server, naive_agent.py) plus verifies
#      code-server (:8080) and take-home zip server (:8000) respond HTTP 200.
#
# Usage:
#   ./scripts/test-instruqt-container.sh [--skip-build]
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_TAG="${INSTRUQT_SIM_IMAGE:-vendorgate-workshop:instruqt-sim}"
CONTAINER_NAME="vendorgate-instruqt-sim-$$"
SKIP_BUILD=0

for arg in "$@"; do
    case "${arg}" in
        --skip-build) SKIP_BUILD=1 ;;
        -h|--help)
            echo "Usage: $0 [--skip-build]"
            exit 0
            ;;
        *)
            echo "Unknown argument: ${arg}" >&2
            exit 2
            ;;
    esac
done

cleanup() {
    docker rm -f "${CONTAINER_NAME}" >/dev/null 2>&1 || true
}
trap cleanup EXIT

if [ "${SKIP_BUILD}" -eq 0 ]; then
    echo "==> Building ${IMAGE_TAG} from instruqt/Dockerfile (linux/amd64)..."
    docker build --platform linux/amd64 -f "${REPO_ROOT}/instruqt/Dockerfile" -t "${IMAGE_TAG}" "${REPO_ROOT}"
fi

echo "==> Starting simulated Instruqt container (${CONTAINER_NAME})..."
docker run -d --platform linux/amd64 --name "${CONTAINER_NAME}" "${IMAGE_TAG}" >/dev/null

# Copy track_scripts into /tmp/instruqt-track-scripts (just as Instruqt mounts lifecycle scripts)
docker cp "${REPO_ROOT}/instruqt/track_scripts/setup-workstation" "${CONTAINER_NAME}:/tmp/setup-workstation"

echo "==> Simulating Instruqt host bootstrap (overwriting /root/.bashrc) + track setup..."
docker exec "${CONTAINER_NAME}" bash -euo pipefail -c '
# 1. Simulate Instruqt host bootstrap overwriting /root/.bashrc with its colored prompt
mkdir -p /opt/instruqt/bootstrap
cat <<"EOF" > /root/.bashrc
export PS1="\[\033[01;32m\]\u@\h\[\033[00m\]:\[\033[01;34m\]\w\[\033[00m\]\$ "
EOF
touch /opt/instruqt/bootstrap/host-bootstrap-completed

# 2. Start in-container FakeLLMServer on port 18080 so zero external keys are needed
nohup uv run --directory /root/workshop python -m tests.fake_llm --host 127.0.0.1 --port 18080 \
    >/tmp/fake-llm.log 2>&1 &
for _ in $(seq 1 30); do
    if python3 -c "import socket; s=socket.create_connection((\"127.0.0.1\", 18080), 0.5); s.close()" 2>/dev/null; then
        break
    fi
    sleep 0.2
done

# 3. Install a local stub secret-broker that writes /root/.litellm-env pointing at FakeLLMServer
mkdir -p /tmp/mock-bin
cat <<"EOF" > /tmp/mock-bin/secret-broker
#!/usr/bin/env bash
set -euo pipefail
cat <<ENV > /root/.litellm-env
export OPENAI_BASE_URL="http://127.0.0.1:18080/v1"
export OPENAI_API_KEY="sk-instruqt-sim-fake-key"
export OPENAI_MODEL="gemini-4-hydrogen"
ENV
EOF
chmod +x /tmp/mock-bin/secret-broker

# 4. Run track_scripts/setup-workstation from /root (exact Instruqt behavior)
cd /root
PATH="/tmp/mock-bin:${PATH}" \
TEMPORAL_LITELLM_BROKER_SECRET="sim-secret" \
    bash /tmp/setup-workstation
'

echo "==> Verifying Editor (:8080) and Download (:8000) services..."
docker exec "${CONTAINER_NAME}" bash -euo pipefail -c '
for _ in $(seq 1 40); do
    if curl -sf http://127.0.0.1:8080 >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
curl -sf http://127.0.0.1:8080 >/dev/null
curl -sf http://127.0.0.1:8000/ >/dev/null
curl -sfI http://127.0.0.1:8000/vendorgate-workshop.zip | grep -qi "200 OK"
echo "    Editor (:8080) and Download (:8000/vendorgate-workshop.zip) OK"
'

echo "==> Verifying tmux tabs start in /root/workshop with LiteLLM env (even when spawned from /root)..."
docker exec "${CONTAINER_NAME}" bash -euo pipefail -c '
# Kill pre-created sessions AND test fresh tab creation from /root using the exact assignment.md cmd
tmux kill-server 2>/dev/null || true
cd /root
for session in server erp worker cli; do
    tmux new-session -d -s "${session}" -c /root/workshop
done
sleep 1

for session in server erp worker cli; do
    tmux send-keys -t "${session}" "pwd > /tmp/pwd_${session} && printf \"%s|%s|%s\" \"\$OPENAI_BASE_URL\" \"\$LLM_MODEL\" \"\$VENDORGATE_URL\" > /tmp/env_${session}" C-m
done
sleep 1

for session in server erp worker cli; do
    actual_pwd="$(cat "/tmp/pwd_${session}")"
    actual_env="$(cat "/tmp/env_${session}")"
    if [ "${actual_pwd}" != "/root/workshop" ]; then
        echo "FAIL: tmux session ${session} started in ${actual_pwd} (expected /root/workshop)" >&2
        exit 1
    fi
    if [ "${actual_env}" != "http://127.0.0.1:18080/v1|gemini-4-hydrogen|http://localhost:8090" ]; then
        echo "FAIL: tmux session ${session} env mismatch: ${actual_env}" >&2
        exit 1
    fi
    echo "    tmux[${session}]: cwd=${actual_pwd}, env OK"
done
'

echo "==> Running Challenge 01 learner commands inside tmux panes (ERP, Server, CLI)..."
docker exec "${CONTAINER_NAME}" bash -euo pipefail -c '
tmux send-keys -t erp "uv run python -m vendorgate.erp_service" C-m
tmux send-keys -t server "temporal server start-dev --ip 0.0.0.0 --ui-ip 0.0.0.0 --db-filename /root/temporal.db" C-m

for _ in $(seq 1 40); do
    if curl -sf http://127.0.0.1:8090/health >/dev/null 2>&1; then
        break
    fi
    sleep 0.25
done
curl -sf http://127.0.0.1:8090/health | jq -e ".status == \"ok\"" >/dev/null

for _ in $(seq 1 60); do
    if temporal operator cluster health --address 127.0.0.1:7233 >/dev/null 2>&1; then
        break
    fi
    sleep 0.5
done
temporal operator cluster health --address 127.0.0.1:7233 >/dev/null

tmux send-keys -t cli "uv run python exercises/01-naive-agent/practice/naive_agent.py acme-cloud && touch /tmp/ch01_done" C-m
for _ in $(seq 1 60); do
    [ -f /tmp/ch01_done ] && break
    sleep 0.5
done
if [ ! -f /tmp/ch01_done ]; then
    echo "FAIL: Challenge 01 naive_agent.py did not finish inside cli tmux pane" >&2
    tmux capture-pane -t cli -p >&2
    exit 1
fi
curl -sf http://127.0.0.1:8090/audit | jq -e ".total_provisions == 1" >/dev/null
echo "    Challenge 01 inside tmux panes: ERP healthy, Temporal healthy, naive_agent.py provisioned acme-cloud (total_provisions=1)"
'

echo "PASS: Simulated Instruqt container verified end-to-end."
