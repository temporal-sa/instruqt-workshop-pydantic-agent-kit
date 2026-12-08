---
slug: human-in-the-loop-approval
type: challenge
title: 5. Long-Running Human-in-the-Loop Legal Approval
teaser: Watch an ungoverned agent approve an uncapped liability clause, then add a durable Temporal Signal, Query, and wait_condition timeout gate that survives Worker kills and expires cleanly.
notes:
- type: text
  contents: |-
    # Durable Human-in-the-Loop Approval with Temporal
    High-stakes enterprise agents must pause for human review before executing
    irreversible side effects — without holding OS threads open or losing LLM context
    across Worker restarts.

    In this challenge you will watch `hyperion-ai` bypass legal review on an uncapped
    liability clause, then implement `@workflow.signal`, `@workflow.query`, and
    `workflow.wait_condition(..., timeout=...)` to enforce a durable Legal Counsel gate
    and test both signal resumption (across a Worker kill) and clean timeout expiration.
tabs:
- id: tab-editor-05
  title: Editor
  type: service
  hostname: workstation
  port: 8080
- id: tab-server-05
  title: Server
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s server -c /root/workshop
- id: tab-erp-05
  title: ERP
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s erp -c /root/workshop
- id: tab-worker-05
  title: Worker
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s worker -c /root/workshop
- id: tab-cli-05
  title: CLI
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s cli -c /root/workshop
- id: tab-temporal-ui-05
  title: Temporal UI
  type: service
  hostname: workstation
  port: 8233
- id: tab-download-05
  title: Download
  type: service
  hostname: workstation
  port: 8000
  new_window: true
difficulty: intermediate
timelimit: 1500
enhanced_loading: null
---

# Challenge 05: Long-Running Human-in-the-Loop Legal Approval

**Goal:** Stop an autonomous agent from signing off on non-standard contract clauses without human oversight by adding a **durable Legal Counsel approval gate** using Temporal **Signals** (`@workflow.signal`), **Queries** (`@workflow.query`), and **`workflow.wait_condition(..., timeout=...)`** — then prove the paused workflow survives a real Worker kill/restart with zero lost context and zero re-prompting, and expires cleanly when Legal Counsel does not respond in time.

## Step 1: Watch the Ungoverned Agent Misbehave First

`05-hitl-approval/practice/agent.py` reuses your **exact same four untouched tool functions** from Challenge 04, split into two explicit phases:
- **`assessment_agent`** (`tools=[check_vendor_compliance, review_contract]`) returns a structured `ContractAssessment`.
- **`provisioning_agent`** (`tools=[provision_vendor, sync_to_erp]`) handles side-effecting provisioning and ERP sync.

Right now, `05-hitl-approval/practice/workflow.py` still behaves like Challenge 04 — it bypasses human review and goes straight to provisioning! Watch what happens when **`hyperion-ai`** (whose contract contains clause **`CL-9.4`: Uncapped Liability & One-Sided Indemnity Waiver**, violating Legal Playbook rules `LP-01` and `LP-02`) runs ungoverned:

1. Start the Challenge 05 Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/05-hitl-approval/practice/worker.py
```

2. In the [button label="CLI"](tab-4) tab, reset the ERP audit ledger and onboard **`hyperion-ai`**:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && uv run python exercises/05-hitl-approval/practice/starter.py hyperion-ai --workflow-id ch05-ungoverned-hyperion-ai
```

3. Observe what just happened:
   - `review_contract` returned `"requires_legal_review": true` and flagged **uncapped liability** (`CL-9.4`).
   - Despite the non-standard liability waiver, the ungoverned workflow bypassed Legal Counsel, called `provision_vendor`, reserved a Purchase Order budget hold, and synced `hyperion-ai` into the ERP — **without a single human approving it!**

4. Switch to the [button label="Worker"](tab-3) tab and press **`Ctrl-C`** to stop the Worker before editing `workflow.py`.

## Step 2: Implement the Durable Legal Counsel Approval Gate

Open **`05-hitl-approval/practice/workflow.py`** in the [button label="Editor"](tab-0) tab and complete the three concise `TODO`s (`agent.py`, `worker.py`, `starter.py`, and `approve.py` are already wired for you!):

1. **`TODO 1` (`@workflow.signal` `submit_legal_decision`)**:
   - Record the incoming `LegalDecision` on the workflow instance:
     ```python
     self._legal_decision = decision
     ```

2. **`TODO 2` (`@workflow.query` `get_approval_context`)**:
   - Return a JSON-serializable copy of the reviewer audit bundle:
     ```python
     return dict(self._approval_context)
     ```

3. **`TODO 3` (`_await_legal_approval`)**:
   - Replace the ungoverned bypass with a durable pause:
     - Populate `self._approval_context` with `"status": "PENDING_LEGAL_REVIEW"`, `"flagged_clause"`, and `"agent_rationale": assessment.summary`.
     - Pause durably using:
       ```python
       try:
           await workflow.wait_condition(
               lambda: self._legal_decision is not None,
               timeout=timedelta(seconds=approval_timeout_seconds),
           )
       except TimeoutError:
           self._approval_context["status"] = "EXPIRED"
           return None
       ```
     - When `self._legal_decision` arrives, update `self._approval_context["status"]` to `"APPROVED"` or `"REJECTED"`, store `reviewer` and `notes`, and return `self._legal_decision`.

> [!TIP]
> If you get stuck, compare your implementation against `05-hitl-approval/solution/workflow.py`.

## Step 3: Pause, Kill the Worker Mid-Wait, Restart, and Approve

1. Restart your Challenge 05 Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/05-hitl-approval/practice/worker.py
```

2. Reset the ERP audit ledger and start onboarding **`hyperion-ai`** (`--no-wait` returns immediately once started) in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && uv run python exercises/05-hitl-approval/practice/starter.py hyperion-ai --workflow-id ch05-hitl-approve-hyperion --no-wait
```

3. Wait 2–3 seconds for assessment to finish, then query the paused workflow's Legal review bundle and verify `provision_count` is still `0` in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/05-hitl-approval/practice/approve.py status ch05-hitl-approve-hyperion && curl -s http://localhost:8090/audit | jq '.total_provisions'
```

You should see `"status": "PENDING_LEGAL_REVIEW"`, the flagged clause, the agent rationale, and `total_provisions: 0`!

### Prediction–Observation–Explanation Checkpoint

> [!IMPORTANT]
> **Predict before you kill the Worker:**
> Right now, `ch05-hitl-approve-hyperion` is paused at `workflow.wait_condition(...)`. If you terminate the Worker process with **`Ctrl-C`** while the workflow is waiting for Legal Counsel:
> 1. Will the workflow lose its compliance/contract assessment or re-prompt the LLM when a new Worker starts?
> 2. Does Temporal hold an OS thread or RAM open while waiting hours (or days) for a human signal?

4. Switch to the [button label="Worker"](tab-3) tab and press **`Ctrl-C`** to kill the Worker while the workflow is paused!

5. Start a fresh Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/05-hitl-approval/practice/worker.py
```

6. Send Legal Counsel's **approval signal** from the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/05-hitl-approval/practice/approve.py approve ch05-hitl-approve-hyperion --reviewer general-counsel@vendorgate.io --notes "Approved with liability cap rider"
```

7. Open [button label="Temporal UI"](tab-5) to view `ch05-hitl-approve-hyperion`, and inspect the ERP audit ledger in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors["hyperion-ai"]'
```

**Observe & Explain:**
- In [button label="Temporal UI"](tab-5), Event History shows **`WorkflowExecutionSignaled`** followed directly by `provisioning_agent` — **zero** re-execution of `check_vendor_compliance`, `review_contract`, or Phase 1 LLM turns!
- Temporal persisted the entire workflow state as an event log; zero worker threads were held during the pause, and `provision_count` is exactly **`1`**.

## Step 4: Verify Clean Timeout Expiration (`TimerFired`)

Real Legal reviews don't always get answered before an SLA deadline. Let's run a second `hyperion-ai` request with a **5-second** approval timeout and let it expire cleanly without sending a signal.

1. Run the short-timeout workflow in the [button label="CLI"](tab-4) tab:

```bash,run
uv run python exercises/05-hitl-approval/practice/starter.py hyperion-ai --workflow-id ch05-hitl-timeout-hyperion --approval-timeout 5
```

2. Observe:
   - After 5 seconds, `workflow.wait_condition` raises `TimeoutError`, the workflow records **`TimerFired`** in Event History, sets approval status to **`EXPIRED`**, and completes cleanly with `"status": "escalated"` and `po_number: null`!
   - Confirm in [button label="Temporal UI"](tab-5) (`TimerFired` event, zero provisioning activities) and check that `hyperion-ai` still has `provision_count == 1` (only from your earlier approved run) in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s http://localhost:8090/audit | jq '.vendors["hyperion-ai"].provision_count'
```

Click **Check** to verify via Temporal Event History that BOTH your signal-approved workflow (`WorkflowExecutionSignaled` + provisioning) AND your timer-expired workflow (`TimerFired` + zero provisioning) completed cleanly!

## Optional Stretch (for fast finishers)

**Start and signal a workflow while ZERO workers are running:**
1. Press **`Ctrl-C`** in the [button label="Worker"](tab-3) tab so zero workers are listening on `vendor-onboarding`.
2. Start a new `hyperion-ai` workflow with `--no-wait` and immediately send `approve.py approve <workflow-id>` — Temporal durably buffers BOTH the workflow start and the incoming signal in Event History even though no Python process is running!
3. Restart your Worker and watch it immediately pick up the buffered workflow + signal and complete onboarding cleanly.
