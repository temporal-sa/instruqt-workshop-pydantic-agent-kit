---
slug: bonus-agent-kit-console
type: challenge
title: 6. (Bonus) Temporal Agent Kit & Built-In Web Console
teaser: Optional bonus finale — replace manual HITL Signal/Query plumbing with Temporal Agent Kit's declarative ToolApprovalPolicy and launch the built-in FastAPI + Svelte Web Console on port 8081.
notes:
- type: text
  contents: |-
    # Optional Bonus: Temporal Agent Kit & Built-In Web Console
    In Challenge 05 you built a durable HITL gate by hand with Signals, Queries,
    and `wait_condition`. Now see how `temporal-agent-kit[pydantic-ai]` collapses
    that boilerplate into declarative `ToolApprovalPolicy` rules and ships a live
    browser Web Console with zero custom frontend code.

    This challenge is intentionally optional and its Check will never block you
    from completing the 2-hour workshop.
tabs:
- id: tab-editor-06
  title: Editor
  type: service
  hostname: workstation
  port: 8080
- id: tab-server-06
  title: Server
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s server -c /root/workshop
- id: tab-erp-06
  title: ERP
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s erp -c /root/workshop
- id: tab-worker-06
  title: Worker
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s worker -c /root/workshop
- id: tab-cli-06
  title: CLI
  type: terminal
  hostname: workstation
  workdir: /root/workshop
  cmd: tmux new-session -A -s cli -c /root/workshop
- id: tab-temporal-ui-06
  title: Temporal UI
  type: service
  hostname: workstation
  port: 8233
- id: tab-download-06
  title: Download
  type: service
  hostname: workstation
  port: 8000
  new_window: true
- id: tab-agent-console-06
  title: Agent Console
  type: service
  hostname: workstation
  port: 8081
difficulty: intermediate
timelimit: 900
enhanced_loading: null
---

# Challenge 06 (Bonus): Upgrade to Temporal Agent Kit & Built-In Web Console

> [!NOTE]
> **Optional Bonus / 5-Minute Instructor Finale:** If you are right at the 2-hour mark, you have already completed the core workshop! This bonus challenge's **Check** is intentionally lenient so it will never block your completion. Stay and explore — or watch the 5-minute finale — to see how **`temporal-agent-kit[pydantic-ai]`** eliminates the manual HITL Signal/Query/CLI polling boilerplate from Challenge 05 and gives you a live browser Web Console with **zero custom frontend code**.

**Goal:** Upgrade `agent.py` and `workflow.py` to **`temporal-agent-kit[pydantic-ai]`** using **`TemporalAgentKitDurability`**, declarative **`ToolApprovalPolicy`**, and **`AgentKitPlugin`**, then drive an end-to-end onboarding session with live streamed tool events and interactive approval cards in the built-in **Agent Console** on port `8081`.

## Why Temporal Agent Kit?

In Challenge 05 you built a rock-solid durable HITL gate by hand (`@workflow.signal`, `@workflow.query`, `workflow.wait_condition`, plus `approve.py`). With **`temporal-agent-kit[pydantic-ai]`**, all of that boilerplate collapses into declarative building blocks — while keeping your **exact same four untouched `async def` ERP tool functions** from Challenge 01!

| Challenge 05 (Manual HITL) | Challenge 06 (Temporal Agent Kit) |
| --- | --- |
| Split `assessment_agent` + `provisioning_agent` | Single `@agent.defn` workflow with `@agent.activity_tool_defn(inherently_safe=...)` |
| Manual `@workflow.signal` + `@workflow.query` + `wait_condition` | Declarative `ToolApprovalPolicy(auto_approve_inherently_safe=True)` |
| Custom CLI polling (`approve.py`) | Built-in FastAPI + Svelte Web Console (`create_agent_kit_app` + `packaged_ui_dist()`) |
| No live token/tool streaming | Live SSE event stream (`TemporalAgentKitDurability` + `kit_model(...)`) |

## Step 1: Wire Temporal Agent Kit in Three Concise TODOs

Open **`06-agent-kit/practice/agent.py`** in the [button label="Editor"](tab-0) tab. Notice that your four `async def` tool functions from Challenge 01–05 are completely unchanged in body — we simply swapped `@agent.tool_plain` for `@agent.activity_tool_defn`:
- Read-only tools (`check_vendor_compliance`, `review_contract`) are marked **`inherently_safe=True`**.
- Side-effecting tools (`provision_vendor`, `sync_to_erp`) are marked **`inherently_safe=False`**.

Complete the three `TODO`s across `agent.py`, `workflow.py`, and `worker.py`:

1. **`06-agent-kit/practice/agent.py` — `TODO 1` (`build_vendor_agent`)**:
   - Wrap `AGENT_KIT_TOOLS` into an in-workflow toolset (`build_kit_toolset`), attach `TemporalAgentKitDurability`, and wrap `build_model()` with `kit_model(...)` for live streaming:
     ```python
     toolset = build_kit_toolset(AGENT_KIT_TOOLS, id="vendor_onboarding_tools")
     durability = TemporalAgentKitDurability(
         model_activity_config=ActivityConfig(
             start_to_close_timeout=timedelta(seconds=60),
         ),
     )
     return Agent(
         kit_model(build_model()),
         name=AGENT_NAME,
         deps_type=KitDeps,
         system_prompt=SYSTEM_PROMPT,
         toolsets=[toolset],
         capabilities=[durability],
     )
     ```

2. **`06-agent-kit/practice/workflow.py` — `TODO 2` (`build_approval_policy`)**:
   - Return a declarative policy that auto-approves read-only tools and pauses for human approval before destructive tools:
     ```python
     return ToolApprovalPolicy(auto_approve_inherently_safe=True)
     ```

3. **`06-agent-kit/practice/worker.py` — `TODO 3` (`build_client_plugins`)**:
   - Register `PydanticAIPlugin()` first and **`AgentKitPlugin(tools=AGENT_KIT_TOOLS)` LAST**:
     ```python
     return [
         PydanticAIPlugin(),
         AgentKitPlugin(tools=AGENT_KIT_TOOLS),
     ]
     ```

> [!IMPORTANT]
> **Plugin ordering matters:** `AgentKitPlugin` **must** be registered **LAST** after `PydanticAIPlugin()` in `Client.connect(..., plugins=[...])` so Agent Kit's data converter and activity registrations compose cleanly.

> [!TIP]
> If you get stuck or want to jump straight to the live Console demo, compare against `06-agent-kit/solution/{agent,workflow,worker}.py`.

## Step 2: Start the Agent Kit Worker and Built-In Web Console

1. Start your Agent Kit Worker in the [button label="Worker"](tab-3) tab:

```bash,run
uv run python exercises/06-agent-kit/practice/worker.py
```

2. Reset the ERP audit ledger and launch the bundled FastAPI + Svelte Web Console on port **`8081`** in the [button label="CLI"](tab-4) tab:

```bash,run
curl -s -X POST http://localhost:8090/audit/reset | jq && uv run python exercises/06-agent-kit/practice/console.py
```

Zero `npm install`, zero Vite build step — `create_agent_kit_app(..., static_dir=packaged_ui_dist())` serves the pre-packaged Svelte Web Console directly from the Python wheel!

## Step 3: Drive a Live Session with Interactive Approval Cards

1. Open the [button label="Agent Console"](tab-7) tab.
2. Start a new session using **Vendor Onboarding Agent** (`VendorOnboardingAgent`).
3. Send the prompt:

```text
Onboard vendor hyperion-ai
```

4. **Watch the live event stream in the Console:**
   - `check_vendor_compliance` (`inherently_safe=True`) and `review_contract` (`inherently_safe=True`) execute **automatically** with live streamed tool events — zero approval prompts!
   - When the agent tries to call **`provision_vendor`** (`inherently_safe=False`), execution pauses durably and renders an **interactive approval card** showing the exact tool arguments (`{"vendor_id": "hyperion-ai"}`).
5. Click **Approve** on `provision_vendor`, then click **Approve** on `sync_to_erp` (or try **Deny** to watch the agent gracefully handle a human rejection without crashing!).
6. Open [button label="Temporal UI"](tab-5) to inspect the underlying `VendorOnboardingAgent` workflow execution and scrub through the full durable Event History, or check `GET /audit` in a second shell to confirm `provision_count == 1`.

Click **Check** whenever you are ready to wrap up the workshop!
