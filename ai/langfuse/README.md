# Langfuse Learning Sandbox — Customer Support Agent

A hands-on local sandbox to learn **open-source Langfuse** using a simulated **E-Commerce Customer Support AI Agent** (Python + `uv` + OpenRouter).

---

## Prerequisites

- **Docker & Docker Compose** (with at least 4 GB RAM allocated)
- **`uv`** (`https://docs.astral.sh/uv/`)
- An **OpenRouter API key** (`https://openrouter.ai/keys`)

---

## Quickstart

### 1. Start Local Langfuse
```bash
docker-compose up -d
```
Wait ~1–2 minutes for Postgres, ClickHouse, Redis, MinIO, and `langfuse-web` to initialize.
Then open **http://localhost:3000** and sign in with the pre-provisioned local admin account:
- **Email:** `admin@local.dev`
- **Password:** `adminpassword`

Your project (`Support Agent Sandbox`) and API keys (`pk-lf-local` / `sk-lf-local`) are already configured automatically.

### 2. Add Your OpenRouter API Key
Edit `.env` and replace `your-openrouter-api-key-here` with your OpenRouter key:
```env
OPENROUTER_API_KEY=sk-or-v1-...
OPENROUTER_MODEL=openai/gpt-4o-mini
OPENROUTER_JUDGE_MODEL=openai/gpt-4o-mini
```

### 3. Install Dependencies
```bash
uv sync
```

---

## Step-by-Step Learning Walkthrough

Run these commands in order and inspect the corresponding tab in **http://localhost:3000** after each step:

### Step 1: Seed Prompts & Golden Dataset
```bash
uv run seed
```
- **What it does:** Creates two versions of `support-agent-system` (`v1` loose prompt vs `production` policy-strict prompt) and a 6-case dataset (`support-agent-golden-set`).
- **Inspect in Langfuse UI:**
  - **Prompts** tab → compare `v1` and `production` versions.
  - **Datasets** tab → open `support-agent-golden-set` to see the 6 test cases.

### Step 2: Simulate Multi-Turn Customer Sessions
```bash
uv run simulate
```
- **What it does:** Runs 5 realistic customer scenarios (eligible refund, expired 45-day refund, in-transit order, damaged monitor escalation, unknown order + shipping FAQ) with simulated `user_feedback` scores.
- **Inspect in Langfuse UI:**
  - **Traces** tab → click any trace to see the nested tree: `support_agent_turn` → OpenAI generation → `search_faq` (retriever) / `lookup_order` / `check_refund_eligibility` / `create_support_ticket` (tools).
  - **Sessions** tab → view multi-turn conversations grouped by `session_id` (`sim-session-01`, etc.).
  - **Dashboard** → view token usage, latency, and estimated costs.

### Step 3: Chat Live in the Terminal
```bash
uv run chat
```
- **What it does:** Starts an interactive chat session where you play the customer and rate each reply (`+` / `-`).
- **Mock Order IDs to try:** `ORD-1001` (eligible refund), `ORD-1002` (expired), `ORD-1003` (in transit), `ORD-1004` (damaged), `ORD-1005` (cancelled).
- **Optional flags:** `uv run chat --model google/gemini-2.5-flash --prompt-label v1`
- **Inspect in Langfuse UI:** Watch your live trace and `user_feedback` scores appear under **Traces** and **Sessions**.

### Step 4: Run Dataset Experiments (Compare Prompts or Models)
```bash
uv run evaluate --compare-prompts
```
- **What it does:** Runs all 6 golden test cases against both `v1` and `production` prompts, scoring each output with:
  1. `tool_usage_accuracy` (programmatic check)
  2. `llm_judge_quality` (LLM-as-a-Judge via OpenRouter)
- **Inspect in Langfuse UI:** **Datasets** → `support-agent-golden-set` → **Runs / Experiments** to compare `v1` vs `production` scores side by side.

You can also compare different models on the same prompt:
```bash
uv run evaluate --model openai/gpt-4o-mini --run-name gpt-4o-mini
uv run evaluate --model google/gemini-2.5-flash --run-name gemini-2.5-flash
```

---

## Useful Commands
- Stop Langfuse: `docker-compose down`
- Stop and wipe all local Langfuse data: `docker-compose down -v`
