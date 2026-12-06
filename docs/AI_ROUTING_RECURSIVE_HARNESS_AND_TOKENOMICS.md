# 🚀 Advanced AI Routing, Recursive MCP Harnesses, and Token Analytics Architecture

This document provides a technical guide and architectural blueprint for three major subsystems of the **GitHub Ops MCP AI Platform**:
1. **Intelligent Model Auto-Selection (Adaptive LLM Routing)**
2. **Recursive Harnessing for Multi-Step MCP Tool Execution**
3. **Token Usage Calculation, Model Telemetry, and Real-Time Billing Integration**

> **Implementation status (2026-12-04)**
> - **§1 Adaptive routing — implemented** in `dashboard/chatbot/router.py` (tiers, candidates, fallback cascade) and
>   `dashboard/chatbot/models.py` (models, tiers, prices). The tier is chosen by a **trained classifier**
>   (`dashboard/chatbot/intent.py`, trained by `ml/train.py`): 92% correct on 50 labelled prompts, against 86% for
>   the keyword rules it replaced (`docs/reports/router_eval.md`, `docs/reports/ml_eval.md`).
>   The model names in §1 below are the ones from when this was written; the live list is in `models.py`.
> - **§2 Recursive harness — implemented** in `dashboard/chatbot/harness.py`: recursive decomposition (sentences,
>   one step per repository, sequences, paired questions, lists; depth ≤ 2, ≤ 6 steps), per-step routing with the
>   trained model (local tool for free, or a paid model chosen for that step's tier), self-healing (clone a missing
>   repository, use the closest branch name, retry temporary errors; safety errors are never retried), context
>   compaction of step results, and one model call at the end to write the answer. Without keys it still splits,
>   runs and repairs. Measured: 80% end-to-end success on the 79 spreadsheet cases on a fresh workspace, against
>   63% without the harness (`docs/reports/ml_eval.md`). Independent sub-agents with their own context were not built.
> - **§3 Token telemetry — implemented:** exact provider token counts are recorded per model in `dashboard/usage.py`;
>   a harness request that uses several models records the summed cost of each. Pre-call token counting (§3.5)
>   was not built.
>
> Sections 1.1, 2.1 and 3.1 describe the code as it was *before* these changes.

---

## 📑 Table of Contents
1. [Intelligent Model Auto-Selection (Adaptive Routing)](#1-intelligent-model-auto-selection-adaptive-routing)
   - [1.1 Current Architecture & Limitations](#11-current-architecture--limitations)
   - [1.2 Modern LLM Routing Paradigms (RouteLLM, FrugalGPT)](#12-modern-llm-routing-paradigms-routellm-frugalgpt)
   - [1.3 Multi-Tier Classification & Decision Matrix](#13-multi-tier-classification--decision-matrix)
   - [1.4 Implementation Blueprint](#14-implementation-blueprint)
2. [Recursive Harness to Supercharge MCP Tools](#2-recursive-harness-to-supercharge-mcp-tools)
   - [2.1 The Single-Shot Limitation in Tool-Augmented AI](#21-the-single-shot-limitation-in-tool-augmented-ai)
   - [2.2 What is a Recursive Harness?](#22-what-is-a-recursive-harness)
   - [2.3 Self-Healing & Automated Git Error Recovery](#23-self-healing--automated-git-error-recovery)
   - [2.4 Hierarchical Sub-Agents & Context Compaction](#24-hierarchical-sub-agents--context-compaction)
   - [2.5 Recursive MCP Execution Flowchart](#25-recursive-mcp-execution-flowchart)
   - [2.6 Concrete Python Recursive Harness Implementation](#26-concrete-python-recursive-harness-implementation)
3. [Token Analytics, Measurement & Model Connection](#3-token-analytics-measurement--model-connection)
   - [3.1 How the Dashboard Currently Calculates Tokens](#31-how-the-dashboard-currently-calculates-tokens)
   - [3.2 Is the Dashboard Connected to Specific AI Models?](#32-is-the-dashboard-connected-to-specific-ai-models)
   - [3.3 Exact Telemetry vs. Sub-Word BPE Estimation](#33-exact-telemetry-vs-sub-word-bpe-estimation)
   - [3.4 Provider-by-Provider Telemetry Mapping](#34-provider-by-provider-telemetry-mapping)
   - [3.5 Upgrading to Exact Pre-Call Token Counting](#35-upgrading-to-exact-pre-call-token-counting)
4. [Unified Implementation Roadmap](#4-unified-implementation-roadmap)

---

## 1. Intelligent Model Auto-Selection (Adaptive Routing)

### 1.1 Current Architecture & Limitations

In the current codebase ([dashboard/chatbot/router.py](../dashboard/chatbot/router.py)), the `auto` model selection operates via a **static API-key waterfall**:

```python
# Current Logic in dashboard/chatbot/router.py
if model == "auto":
    if api_keys.get("openai"):
        model = "gpt-4o-mini"
    elif api_keys.get("gemini"):
        model = "gemini-2.0-flash"
    elif api_keys.get("anthropic"):
        model = "claude-3-5-haiku"
    elif api_keys.get("groq"):
        model = "llama-3.3-70b"
    else:
        model = "smart-agent"
```

#### Why this needs improvement:
1. **Blind to Task Complexity:** A simple query like `"list branches"` gets sent to a paid cloud model if an OpenAI key is configured, burning API credits unnecessarily.
2. **Blind to Reasoning Requirements:** A difficult multi-file diff debugging request (*"Inspect commit 4f2a and find the root cause of the memory leak in the C++ binding"*) gets routed to a cheap model (`gpt-4o-mini`) simply because OpenAI is first in the list, rather than routing to a high-reasoning frontier model like `claude-3-5-sonnet` or `gemini-1.5-pro`.
3. **No Latency or Cost Optimization:** The system does not balance latency budgets (e.g., Groq at 800 tokens/sec vs. GPT-4o at 80 tokens/sec) or dollar constraints.

---

### 1.2 Modern LLM Routing Paradigms (RouteLLM, FrugalGPT)

Recent research papers in AI systems—specifically **FrugalGPT** (Chen et al., NeurIPS 2023) and **RouteLLM** (Ong et al., LMSYS 2024)—demonstrate that **up to 85% of queries can be resolved by small/specialized models without loss in benchmark performance**, dropping total execution costs by 70–80%.

```
                         ┌────────────────────────────────────────┐
                         │       User Natural Language Query       │
                         └───────────────────┬────────────────────┘
                                             │
                                  [ Intent & Complexity ]
                                  [ Scorer (Embeddings) ]
                                             │
             ┌───────────────────────────────┼──────────────────────────────┐
             ▼                               ▼                              ▼
     [ Tier 0: Free / Local ]       [ Tier 1: Fast Slender ]       [ Tier 2: Frontier Heavy ]
     • Regex & Smart Agent          • Gemini 2.0 Flash             • Claude 3.5 Sonnet
     • Deterministic Git CLI        • GPT-4o-mini / Groq LLaMA     • OpenAI GPT-4o
     • Cost: $0.00 / Latency: 5ms   • Cost: ~$0.15/1M | 200ms      • Cost: ~$3.00/1M | 1500ms
     • Tasks: clone, pull, branches • Tasks: search, stats, readme • Tasks: diff debugging, logic
```

---

### 1.3 Multi-Tier Classification & Decision Matrix

To achieve optimal routing, queries are evaluated across three dimensions:
1. **Grammar & Structural Determinism:** Does the query map directly to a known tool argument without requiring linguistic reasoning? (e.g. `clone octocat/Hello-World`).
2. **Output Token Size & Reasoning Depth:** Does the response require multi-step chain-of-thought, code synthesis, or cross-repository comparisons?
3. **Context Length Requirement:** Does the prompt inject large git diffs or file histories requiring a 1M+ context window (Gemini 1.5 Pro)?

| Tier | Model Candidates | Task Archetypes | Cost per 1M Input | Typical Latency |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 0: Deterministic Symbolic** | Built-in Smart Agent (Local CLI) | Direct Git actions: `clone`, `pull`, `checkout`, `list_branches`, `get_status` | **$0.00** | < 15ms |
| **Tier 1: Slender Fast LLM** | Google Gemini 2.0 Flash, Groq LLaMA 3.3 70B, GPT-4o-mini | Search filtering, contributor summarization, README analysis, single-file history | **$0.10 – $0.59** | 150ms – 400ms |
| **Tier 2: Frontier Reasoning** | Anthropic Claude 3.5 Sonnet, OpenAI GPT-4o, Gemini 1.5 Pro | Multi-branch diff analysis, merge conflict resolution, architecture audits, security reviews | **$2.50 – $3.00** | 1200ms – 3000ms |

---

### 1.4 Implementation Blueprint

Replace the static key check in `dashboard/chatbot/router.py` with an **Adaptive Semantic Router**:

```python
# Proposed Adaptive Router Implementation
import re
from typing import Dict, Any

class AdaptiveModelRouter:
    @staticmethod
    def classify_query_complexity(prompt: str) -> str:
        prompt_lower = prompt.lower()
        
        # Tier 0: Direct deterministic git operations
        tier_0_patterns = [
            r"^(clone|pull|checkout|switch to)\b",
            r"\b(list branches|show status|git status|working tree)\b",
            r"^list (commits|open issues|pull requests)$"
        ]
        for pattern in tier_0_patterns:
            if re.search(pattern, prompt_lower):
                return "tier_0"
        
        # Tier 2: Deep reasoning, architectural synthesis, multi-step debugging
        tier_2_keywords = [
            "conflict", "debug", "root cause", "memory leak", "security",
            "vulnerability", "audit", "refactor", "compare branches",
            "why did", "explain the difference", "architecture", "diff logic"
        ]
        if any(w in prompt_lower for w in tier_2_keywords) or len(prompt.split()) > 45:
            return "tier_2"
            
        # Tier 1: General search, retrieval, statistical summaries
        return "tier_1"

    @classmethod
    def select_optimal_model(cls, prompt: str, api_keys: Dict[str, str]) -> str:
        tier = cls.classify_query_complexity(prompt)
        
        if tier == "tier_0":
            return "smart-agent"
            
        if tier == "tier_1":
            if api_keys.get("groq"):
                return "llama-3.3-70b"       # Fastest inference (<200ms)
            if api_keys.get("gemini"):
                return "gemini-2.0-flash"     # Extremely economical & fast ($0.10/1M)
            if api_keys.get("openai"):
                return "gpt-4o-mini"
            return "smart-agent"
            
        if tier == "tier_2":
            if api_keys.get("anthropic"):
                return "claude-3-5-sonnet"    # Industry benchmark for code reasoning
            if api_keys.get("openai"):
                return "gpt-4o"
            if api_keys.get("gemini"):
                return "gemini-1.5-pro"       # 2M token context for massive diffs
            return "smart-agent"
```

---

## 2. Recursive Harness to Supercharge MCP Tools

### 2.1 The Single-Shot Limitation in Tool-Augmented AI

Currently, the server executes tools in a **single turn** (Single-Shot):
1. User supplies prompt.
2. AI selects **one** MCP tool.
3. Tool runs via subprocess (`git` or `gh`).
4. Output is formatted and sent back.

**The Limitation:** Real-world software engineering is inherently non-linear and multi-step. For example:
> *"Clone octocat/Spoon-Knife, create a branch named `fix-typo`, modify the README to fix the spelling error, and show me the git diff."*

A single tool call cannot accomplish this. If tool 1 (`clone_repo`) succeeds, the AI must inspect the clone result, formulate tool 2 (`checkout_branch`), then tool 3 (`get_diff`), dynamically adjusting if an intermediate step fails.

---

### 2.2 What is a Recursive Harness?

A **Recursive Harness** wraps the MCP Client and Tool Registry in an **autonomous execution loop (ReAct / Tree-of-Thought)**:
* **Terminal Condition:** The model continues looping until it outputs a final human answer or hits `max_depth` ($K \le 8$).
* **Dynamic Context Augmentation:** The result of tool call $t_i$ becomes part of the conversation context for tool call $t_{i+1}$.
* **Multi-Branching Backtracking:** If an operation causes a non-zero exit code or git conflict, the harness backtracks to a previous clean state.

---

### 2.3 Self-Healing & Automated Git Error Recovery

When executing git commands in a headless environment, errors frequently occur:
* `fatal: destination path already exists`
* `error: Your local changes to the following files would be overwritten by checkout`
* `CONFLICT (content): Merge conflict in ...`

A recursive harness intercepts these errors from `stderr`, injects them into the agent's observation context, and instructs the agent to fix the issue:

```
[Tool Call 1]: checkout_branch("dev")
      │
      ▼ (Returns Stderr: "error: uncommitted local changes")
[Harness Feedback]: "Tool failed with uncommitted changes. Formulate a recovery action."
      │
      ▼
[Tool Call 2 (Recovery)]: stash_changes("auto-stash before dev checkout")
      │
      ▼ (Returns Success)
[Tool Call 3 (Retry)]: checkout_branch("dev")
      │
      ▼ (Returns Success)
[Terminal Synthesis]: "Stashed uncommitted changes and cleanly switched to 'dev'."
```

---

### 2.4 Hierarchical Sub-Agents & Context Compaction

When operations produce large payloads (e.g., `git log -p` producing 10,000 lines of diffs), feeding the raw output back into the prompt blows past token limits and incurs high latency.

A recursive harness solves this with **hierarchical map-reduce summarization**:
1. Tool returns 250 KB diff.
2. The harness invokes an internal child agent (running on a fast tier like Gemini Flash or LLaMA 70B) to condense the diff into an AST summary.
3. Only the distilled 500-token summary is passed back to the primary reasoning agent.

---

### 2.5 Recursive MCP Execution Flowchart

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Router as Adaptive Router
    participant Harness as Recursive MCP Harness
    participant LLM as Frontier Reasoning Model
    participant MCP as Git / GitHub MCP Server

    User->>Router: "Sync branch, check conflicts & report diff"
    Router->>Harness: Initialize Harness (max_depth=5)
    
    loop Recursive ReAct Loop (Depth <= max_depth)
        Harness->>LLM: Prompt + Conversation History + Available Tools
        LLM-->>Harness: Tool Call Request: pull_latest()
        Harness->>MCP: Execute pull_latest()
        MCP-->>Harness: Result: CONFLICT in src/server.py
        
        alt Error or Intermediate Step Detected
            Harness->>Harness: Inject Tool Observation into Context
            Harness->>LLM: Tool Result + "Conflict detected. Next action?"
            LLM-->>Harness: Tool Call Request: get_diff()
            Harness->>MCP: Execute get_diff()
            MCP-->>Harness: Diff output with conflict markers
        else Terminal Condition
            LLM-->>Harness: Final Synthesized Markdown Answer
        end
    end

    Harness-->>User: Complete Multi-Step Report with Conflict Analysis
```

---

### 2.6 Concrete Python Recursive Harness Implementation

```python
"""
Recursive MCP Agentic Harness
Orchestrates multi-turn reasoning and tool execution with automatic error recovery.
"""

import json
from typing import Any, Dict, List, Optional
from .mcp_manager import mcp_manager

class RecursiveMCPHarness:
    def __init__(self, max_depth: int = 5):
        self.max_depth = max_depth

    async def run_loop(
        self,
        initial_prompt: str,
        llm_client: Any,
        model: str,
        tools_schema: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Executes an autonomous ReAct loop with recursive tool dispatch.
        """
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a GitHub Ops autonomous engineer. You can call tools recursively "
                    "to inspect, clone, branch, and analyze repositories. When you have collected "
                    "all necessary data or completed the requested operations, provide your final response."
                )
            },
            {"role": "user", "content": initial_prompt}
        ]

        depth = 0
        execution_trace = []
        cumulative_tokens = 0

        while depth < self.max_depth:
            depth += 1
            
            # 1. Ask model for thought and action
            response = await llm_client.generate(model=model, messages=messages, tools=tools_schema)
            cumulative_tokens += response.usage.total_tokens
            
            # If the model produced a final text answer without tool calls, we are done
            if not response.tool_calls:
                return {
                    "ok": True,
                    "depth_reached": depth,
                    "final_answer": response.content,
                    "execution_trace": execution_trace,
                    "total_tokens": cumulative_tokens
                }

            # 2. Execute requested tool
            for tool_call in response.tool_calls:
                fn_name = tool_call.name
                fn_args = tool_call.arguments
                
                # Execute against MCP Server
                tool_output = mcp_manager.execute_tool(fn_name, fn_args)
                
                execution_trace.append({
                    "step": depth,
                    "tool": fn_name,
                    "arguments": fn_args,
                    "ok": tool_output.get("ok", True),
                    "execution_ms": tool_output.get("execution_ms", 0)
                })

                # 3. Feed tool observation back to context for next recursive cycle
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [tool_call]
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(tool_output)
                })

        # Max depth fallback
        return {
            "ok": False,
            "error": f"Max recursive depth ({self.max_depth}) reached without terminal resolution.",
            "execution_trace": execution_trace,
            "total_tokens": cumulative_tokens
        }
```

---

## 3. Token Analytics, Measurement & Model Connection

### 3.1 How the Dashboard Currently Calculates Tokens

The token calculation pipeline is implemented in [dashboard/usage.py](../dashboard/usage.py).

Whenever an interaction completes, `token_tracker.record_usage()` is invoked with:
* The user's prompt string
* The executed tool metadata and raw output JSON
* The assistant's final response string
* The active model identifier

```
                     ┌────────────────────────────────────┐
                     │          AI Interaction            │
                     └─────────────────┬──────────────────┘
                                       │
                    Is exact token metadata provided 
                        by the provider response?
                                       │
                      ┌────────────────┴───────────────┐
                      ▼ YES                            ▼ NO (Smart Agent / Fallback)
         ┌─────────────────────────────┐  ┌──────────────────────────────────────────┐
         │ Extract Exact Telemetry:    │  │ Sub-word BPE Estimation Formula:         │
         │ • OpenAI: usage.prompt_t    │  │ • Input = (|Prompt| + |ToolData|) / 3.8  │
         │ • Gemini: usageMetadata     │  │ • Overhead = +250 tokens (Tool Schema)   │
         │ • Claude: input/output_tok  │  │ • Output = |AI_Response| / 3.8           │
         └──────────────┬──────────────┘  └────────────────────┬─────────────────────┘
                        │                                      │
                        └──────────────────┬───────────────────┘
                                           ▼
                       ┌───────────────────────────────────────┐
                       │ Cost Formulation:                     │
                       │ Cost = (Input_Tok / 1M) * Rate_Input  │
                       │      + (Output_Tok / 1M) * Rate_Out   │
                       └───────────────────┬───────────────────┘
                                           ▼
                       ┌───────────────────────────────────────┐
                       │ Update Cumulative & Per-Model Records │
                       │ Push to Dashboard via /api/status     │
                       └───────────────────────────────────────┘
```

---

### 3.2 Is the Dashboard Connected to Specific AI Models?

**Yes.** The dashboard connects directly to the specific AI model in multiple ways:

1. **Per-Model Usage Segmentation:**
   In [dashboard/usage.py](../dashboard/usage.py), the tracker updates an internal hash table partitioned by the exact model key:
   ```python
   # Inside usage.py
   if model not in self.per_model_tokens:
       self.per_model_tokens[model] = {
           "prompt_tokens": 0,
           "completion_tokens": 0,
           "total_tokens": 0,
           "cost_usd": 0.0,
           "requests": 0,
       }
   self.per_model_tokens[model]["prompt_tokens"] += prompt_tokens
   self.per_model_tokens[model]["completion_tokens"] += completion_tokens
   self.per_model_tokens[model]["cost_usd"] += cost_usd
   ```

2. **Differentiated Cost Multipliers:**
   Each model has separate pricing rates per million tokens defined in `MODEL_PRICING`:
   * `gpt-4o`: $2.50 / $10.00
   * `claude-3-5-sonnet`: $3.00 / $15.00
   * `gemini-2.0-flash`: $0.10 / $0.40
   * `smart-agent` (Local): **$0.00 / $0.00**

3. **Per-Message Model Attribution in Chat UI:**
   Every message bubble in the frontend displays the exact model that processed that turn along with its specific token consumption and estimated dollar cost:
   ```html
   <!-- Rendered in UI -->
   GitOps AI • Google gemini-2.0-flash • 1,420 tokens ($0.0003) • 08:30 PM
   ```

---

### 3.3 Exact Telemetry vs. Sub-Word BPE Estimation

The platform supports a hybrid measurement model:

#### Strategy A: Direct API Response Extraction (Frontier Cloud Models)
When calling OpenAI, Anthropic, Gemini, Groq, or Ollama, the model's server computes the exact token count during forward pass generation and includes it in the HTTP response headers/body. The dashboard reads this value directly, achieving **100% telemetry precision**.

#### Strategy B: Sub-Word BPE Heuristic (Smart Autonomous Agent / Local Fallback)
For offline local execution where an API does not return a `usage` dictionary, the tracker uses the heuristic:

$$\text{Tokens}_{\text{prompt}} = \left\lceil \frac{\text{len}(P_{\text{prompt}})}{3.8} \right\rceil + \left\lceil \frac{\text{len}(D_{\text{tool\_output}})}{3.8} \right\rceil + \Omega_{\text{schema}}$$

Where $\Omega_{\text{schema}} = 250$ accounts for the JSON schema definitions of the MCP tools injected into the context window.

---

### 3.4 Provider-by-Provider Telemetry Mapping

The table below outlines how tokens are harvested from each provider across the codebase:

| Provider | Model Identifier | Response Payload Extraction Path | Exact / Estimated |
| :--- | :--- | :--- | :--- |
| **OpenAI** | `gpt-4o`, `gpt-4o-mini`, `o1-mini` | `response.json()["usage"]["prompt_tokens"]`<br>`response.json()["usage"]["completion_tokens"]` | **Exact API Telemetry** |
| **Google Gemini** | `gemini-2.0-flash`, `gemini-1.5-pro` | `response.json()["usageMetadata"]["promptTokenCount"]`<br>`response.json()["usageMetadata"]["candidatesTokenCount"]` | **Exact API Telemetry** |
| **Anthropic** | `claude-3-5-sonnet`, `claude-3-5-haiku` | `response.json()["usage"]["input_tokens"]`<br>`response.json()["usage"]["output_tokens"]` | **Exact API Telemetry** |
| **Groq** | `llama-3.3-70b` | `response.json()["usage"]["prompt_tokens"]`<br>`response.json()["usage"]["completion_tokens"]` | **Exact API Telemetry** |
| **Ollama** | `llama3.1`, `codellama` | `response.json()["prompt_eval_count"]`<br>`response.json()["eval_count"]` | **Exact Local Telemetry** |
| **Smart Agent** | `smart-agent` | `estimate_tokens(prompt) + estimate_tokens(tool_data) + 250` | **BPE Heuristic Estimate** |

---

### 3.5 Upgrading to Exact Pre-Call Token Counting

To preview token counts in the composer input box *before* the user sends a prompt, client-side libraries can be linked:

1. **OpenAI Models (`gpt-4o`, `gpt-4o-mini`):** Use `tiktoken` (cl100k_base or o200k_base encoding) in Python or `js-tiktoken` in the browser.
2. **Anthropic Claude Models:** Call Anthropic's `/v1/messages/count_tokens` endpoint for server-side token validation.
3. **Google Gemini Models:** Use the `countTokens` REST endpoint (`models/gemini-2.0-flash:countTokens`).

This allows the UI's `~0 tokens` label to reflect the exact byte-pair token count before the request leaves the browser.

---

## 4. Unified Implementation Roadmap

```mermaid
timeline
    title System Upgrade Phases
    Phase 1 : Semantic Intent Router : Query Complexity Classification : Dynamic Tier Dispatch (Tier 0 / 1 / 2)
    Phase 2 : Recursive MCP Harness : Multi-step ReAct loop : Automated Error Recovery & Git Stashing : Hierarchical Context Condensation
    Phase 3 : Exact Tokenization & Billing : Pre-call tiktoken counting : Per-model breakdown charts : Budget alerts & soft spending caps
```

### Next Steps for Implementation:
1. **Activate the Adaptive Semantic Router:** Update `dashboard/chatbot/router.py` using the `AdaptiveModelRouter` class outlined in Section 1.4.
2. **Implement the Multi-Turn Loop:** Wrap `mcp_manager` calls in `RecursiveMCPHarness` to support multi-step git workflows.
3. **Enhance Token Visualizations:** In [dashboard/static/js/analytics.js](../dashboard/static/js/analytics.js), populate the Token Analytics modal with a per-model breakdown table utilizing the `per_model_tokens` dictionary already computed in `token_tracker.py`.
