# Durable AI Agents with Pydantic AI, Gemini & Temporal

A hands-on 2-hour Python workshop that evolves a fragile, plain-Python vendor-onboarding agent into a durable, policy-guarded, human-in-the-loop Temporal application — with an optional bonus upgrade to **Temporal Agent Kit** and its built-in Web Console.

## Workshop Scenario: VendorGate

You are building an autonomous vendor-onboarding agent for **VendorGate** that talks to a local Mock ERP & Compliance service (`vendorgate.erp_service`, port `8090`). The agent vets three realistic vendor personas:

| Vendor ID | Profile | Expected Path |
| --- | --- | --- |
| `acme-cloud` | Standard compliant SaaS vendor ($48,000) | Compliance -> Contract Review -> Provision -> ERP Sync (**Approved**) |
| `shadow-data` | Sanctioned / prohibited entity (ERP returns HTTP `403 POLICY_DENIED`) | Fails fast on attempt 1 with a non-retryable `PolicyDenialError` (**Rejected**) |
| `hyperion-ai` | Enterprise AI vendor with a non-standard unlimited liability clause | Pauses durably for **Legal Counsel** approval (Signal or Timer expiration) |

## Repository Layout

```text
.
├── exercises/
│   ├── 01-naive-agent/        # Plain Python while-loop agent + ERP chaos crash demo
│   ├── 02-pydantic-ai/        # Typed tools & structured output with Pydantic AI
│   ├── 03-durable-agent/      # Durable execution with TemporalDurability + worker kill recovery
│   ├── 04-guardrails-retries/ # Non-retryable 4xx policy denials vs. retryable 503 outages
│   ├── 05-hitl-approval/      # Durable Legal Counsel HITL Signal + Timer + Query gate
│   └── 06-agent-kit/          # Bonus: Temporal Agent Kit + built-in Svelte Web Console
├── instruqt/                  # Instruqt track definition, Dockerfile, assignments, check/solve scripts
├── vendorgate/                # Shared Mock ERP service, vendor catalog, and LLM model factory
├── scripts/                   # Validation gate, end-to-end smoke test, UX validator, take-home packager
├── downloads/                 # Landing page served on port 8000 for the take-home zip
└── tests/                     # Deterministic unit & integration test suite + FakeLLMServer
```

---

## Local Laptop Quick-Start

### Prerequisites

- **Python 3.13** (managed automatically by `uv`, pinned via `.python-version` and `requires-python = ">=3.13,<3.15"`)
- **[uv](https://docs.astral.sh/uv/getting-started/installation/)**
- **[Temporal CLI](https://docs.temporal.io/cli#install)** (`temporal`)
- **`jq`** and **`curl`** (for inspecting ERP audit ledgers and running check scripts)

### 1. Install Dependencies

```bash
uv sync --python 3.13
```

### 2. Configure LLM Credentials

The shared model factory (`vendorgate/model_factory.py`) supports two credential paths in priority order:

**Option A — Direct Google Gemini (recommended for local laptops):**

```bash
export GEMINI_API_KEY="your-gemini-api-key"
export LLM_MODEL="gemini-4-hydrogen"   # optional; defaults to gemini-4-hydrogen
```

**Option B — LiteLLM / OpenAI-compatible Gateway (Instruqt default):**

```bash
export OPENAI_BASE_URL="https://your-litellm-gateway/v1"
export OPENAI_API_KEY="your-virtual-key"
export LLM_MODEL="gemini-4-hydrogen"        # optional; falls back to OPENAI_MODEL or gemini-4-hydrogen
```

### 3. Start Local Services

Open two terminals in the repository root:

```bash
# Terminal 1: VendorGate Mock ERP & Compliance Service (port 8090)
uv run vendorgate-erp
# (equivalent to: uv run python -m vendorgate.erp_service)
```

```bash
# Terminal 2: Temporal Dev Server (gRPC 7233, Web UI http://localhost:8233)
temporal server start-dev --ip 0.0.0.0 --ui-ip 0.0.0.0
```

### 4. Follow the Exercises

Work through `exercises/01-naive-agent/README.md` through `exercises/06-agent-kit/README.md` in order. Each exercise includes:

- `practice/` — starter code with guided `TODO` markers
- `solution/` — complete reference implementation

---

## Validation Gate, Smoke Testing & Live Gemini Hydrogen (gemini-4-hydrogen) Pre-Flight

### Full CI Validation Gate (`validate-all.sh`)

Run the entire validation suite (pytest unit/integration tests, README-to-assignment sync & static Instruqt UX checks, and the full 6-challenge deterministic smoke test) in one command:

```bash
./scripts/validate-all.sh
```

No live LLM API keys are required. All automated tests and the default smoke test run against `tests/fake_llm.py` (`OPENAI_BASE_URL` seam) and leave the repository's `practice/` files untouched.

### Deterministic End-to-End Smoke Test (`smoke-test.sh`)

Runs Challenges 01 through 06 sequentially against a single ephemeral `temporal server start-dev`, real VendorGate Mock ERP, real Python workers (including real `SIGKILL` worker kills + restarts mid-retry in Challenge 03 and mid-HITL pause in Challenge 05), and every Instruqt `setup-workstation`, `solve-workstation`, and `check-workstation` script on an isolated temp copy:

```bash
./scripts/smoke-test.sh
```

### Live Gemini Hydrogen (gemini-4-hydrogen) Pre-Flight Verification (`--live-llm`)

Before walking into a live customer workshop, verify real Gemini Hydrogen (gemini-4-hydrogen) tool calling and structured outputs end-to-end by running the exact same smoke test with `--live-llm`:

```bash
# Against LiteLLM / Gemini Hydrogen (gemini-4-hydrogen)
export OPENAI_BASE_URL="https://litellm-gateway.example/v1"
export OPENAI_API_KEY="sk-..."
export LLM_MODEL="gemini-4-hydrogen"
./scripts/smoke-test.sh --live-llm

# Or directly against Google Gemini
export GEMINI_API_KEY="AIza..."
export LLM_MODEL="gemini-4-hydrogen"
./scripts/smoke-test.sh --live-llm
```

If credentials are missing, `--live-llm` fails immediately with actionable setup instructions before starting any background services.

### Content Sync & Static UX Validation

Whenever you edit an exercise `exercises/0X-*/README.md`, synchronize the matching `instruqt/0X-*/assignment.md` body and validate Instruqt UX hygiene:

```bash
uv run --python 3.13 python scripts/sync_instruqt_content.py
uv run --python 3.13 python scripts/validate_instruqt_ux.py
```

---

## Take-Home Download Packaging

Instruqt exposes a **Download** tab on port `8000` serving a clean, standalone zip archive (`vendorgate-workshop.zip`) built from the repository's pristine starter files, solutions, mock ERP service, and project lockfiles.

To build the take-home archive locally (the same script is invoked by `instruqt/Dockerfile`):

```bash
./scripts/build-take-home-zip.sh ./dist
```

Extracting `./dist/vendorgate-workshop.zip` produces a self-contained `vendorgate-workshop/` folder that learners can run directly on their laptop with `uv sync` and zero Instruqt infrastructure.

---

## Instruqt Publishing & `tmprl-demo-cloud-registry` Compatibility

### 1. Build and Push the Sandbox Container Image

Build from the repository root targeting `linux/amd64` (required by Instruqt):

```bash
docker build --platform linux/amd64 -f instruqt/Dockerfile \
  -t ghcr.io/temporal-sa/vendorgate-workshop:v1 .

docker push ghcr.io/temporal-sa/vendorgate-workshop:v1
```

If you publish under a different tag, update `image:` in `instruqt/config.yml`.

### 2. Push the Track to Instruqt

```bash
cd instruqt
instruqt track validate
instruqt track push
```

### 3. `tmprl-demo-cloud-registry` Compatibility

This track follows Temporal Solutions Architecture conventions for automated registration and delivery via `tmprl-demo-cloud-registry`:

- Track slug (`pydantic-ai-temporal-vendor-contracting`), `track.yml`, and `config.yml` live cleanly under `instruqt/`.
- Challenges are strictly numbered `01-` through `06-` (avoiding Instruqt's `00-` silent-drop bug).
- Track secret `TEMPORAL_LITELLM_BROKER_SECRET` is declared in `instruqt/config.yml` and consumed by `instruqt/track_scripts/setup-workstation`.
- Exposed ports: `8080` (VS Code `code-server`), `8233` (Temporal Web UI), `8000` (Take-home Download), and `8081` (Challenge 06 Agent Kit Web Console).

---

## LiteLLM Secret-Broker Configuration & Troubleshooting

On Instruqt, `instruqt/track_scripts/setup-workstation` mints a per-attendee virtual LiteLLM key for `gemini-4-hydrogen` using Temporal's `secret-broker` CLI:

1. **Track Secret**: Configure `TEMPORAL_LITELLM_BROKER_SECRET` in the Instruqt track settings before launching sessions.
2. **Environment File**: `secret-broker litellm --duration=1d --budget=5 --model=gemini-4-hydrogen --default-model=gemini-4-hydrogen` writes `/root/.litellm-env`, exporting `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL`, and `LLM_MODEL`.
3. **Auto-Sourcing**: `/etc/bash.bashrc` and `/root/.bashrc` automatically source `/root/.litellm-env` for every persistent `tmux` terminal tab, and every `solve-workstation` script sources it explicitly.

### Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `ERROR: TEMPORAL_LITELLM_BROKER_SECRET is not set` during track setup | Track secret not bound in Instruqt | Add `TEMPORAL_LITELLM_BROKER_SECRET` under Instruqt Track Secrets and restart the sandbox |
| `ModelConfigurationError: No LLM credentials configured` in a terminal | Shell started before `/root/.litellm-env` was written | Run `source /root/.litellm-env` and verify `env \| grep -E 'OPENAI_\|LLM_MODEL'` |
| `401 Unauthorized` or budget exceeded from LiteLLM | Virtual key expired (`1d`) or hit `$5` cap | Re-run `secret-broker litellm --duration=1d --budget=5 --model=gemini-4-hydrogen --default-model=gemini-4-hydrogen && source /root/.litellm-env` |
| Wrong model slug returned by gateway | `LLM_MODEL` / `OPENAI_MODEL` mismatch | Check `cat /root/.litellm-env` and override `export LLM_MODEL=gemini-4-hydrogen` if needed |

---

## 2-Hour On-Site Instructor Pacing Guide

Designed for a **120-minute live workshop**: **100 minutes** of core hands-on challenges (Challenges 01–05), **20 minutes** of built-in buffer/Q&A/troubleshooting, and an **optional 5-minute Bonus Challenge 06 finale** (instructor live demo or fast-finisher self-paced track).

| Block | Duration | Cumulative | Focus & Key Teaching Moment |
| --- | --- | --- | --- |
| **Welcome & Scenario Framing** | 5 min | 0:05 | Introduce VendorGate, the 3 vendor personas, and why agents fail in production |
| **Challenge 01: Meet the Naive Agent** | 15 min | 0:20 | Start ERP + Temporal dev server; run `agent.py` healthy, then enable chaos (`503`) and retry to witness **double provisioning ($96k)** and re-billed LLM turns |
| **Challenge 02: Adopt Pydantic AI** | 20 min | 0:40 | Start from Ch 01's `agent.py`; delete the naive loop & schemas, add `Agent`, `@agent.tool_plain` on the existing tools, and `output_type=OnboardingDecision` — **then prove it still crashes and double-provisions under chaos** |
| **Challenge 03: Make the Agent Durable** | 25 min | 1:05 | Start from Ch 02's `agent.py`; add `capabilities=[TemporalDurability(...)]`, wrap it in a ~15-line `workflow.py`, and wire `PydanticAIPlugin`/`AgentPlugin`; enable chaos, **kill the Worker mid-retry (`Ctrl+C` / `kill -9`)**, restart it, turn chaos off, and verify **`provision_count == 1`** + Temporal Event History replay |
| **Challenge 04: Deterministic Guardrails & Retries** | 15 min | 1:20 | Contrast transient `503` outages (retry forever) vs. permanent `403 POLICY_DENIED` (`shadow-data`); fail fast on attempt 1 with `ApplicationError(..., non_retryable=True)` + `RetryPolicy(non_retryable_error_types=...)`, then run `acme-cloud` regression |
| **Challenge 05: Human-in-the-Loop Legal Approval** | 20 min | 1:40 | Onboard `hyperion-ai`; pause durably on `workflow.wait_condition` for Legal Counsel Signal with timeout; **kill & restart the Worker while paused** (zero compute while waiting); approve via Signal, then run a short-timeout expiration path |
| **Buffer, Q&A & Wrap-Up** | 15–20 min | 2:00 | Absorb setup friction, inspect Temporal Web UI Event Histories together, share take-home zip (`Download` tab) |
| **Challenge 06 (Bonus Finale): Temporal Agent Kit** | 5 min (opt.) | +0:05 | Live instructor finale or fast-finisher bonus: show how `TemporalAgentKitDurability`, `@agent.activity_tool_defn(inherently_safe=...)`, and `create_agent_kit_app` replace hand-rolled HITL plumbing with a built-in Web Console (port `8081`) |

### Instructor Tips

- **Check-point pacing**: Aim to finish Challenge 03 right around the 65-minute mark — the Worker kill + exact-once recovery moment is the workshop's centerpiece "aha!" moment.
- **Unblocking learners**: Every challenge has an Instruqt **Solve** button (or `exercises/0X-*/solution/`) so a learner who falls behind can catch up cleanly before the next challenge.
- **Challenge 06 is intentionally non-blocking**: Its check script always exits cleanly so attendees finishing right at the 2-hour mark can complete the track and download the take-home zip immediately.
