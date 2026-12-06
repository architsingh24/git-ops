# 📦 Project Documentation & Submission Pack (For Claude / LLMs)

This document aggregates all internal architectural details, specifications, requirements, and prompts needed for Claude (or any AI) to generate a complete **Project Report**, **PowerPoint Presentation (PPT)**, and **Software Requirements Specification (IEEE 830 SRS)** for the `github-ops-mcp` project.

---

## 📑 Table of Contents

1. [What Files to Upload to Claude](#1-what-files-to-upload-to-claude)
2. [Master Project Dossier (Copy & Paste Reference)](#2-master-project-dossier)
3. [Ready-to-Use Prompt: Comprehensive Project Report](#3-prompt-for-comprehensive-project-report)
4. [Ready-to-Use Prompt: Presentation Slides (PPT)](#4-prompt-for-presentation-slides-ppt)
5. [Ready-to-Use Prompt: Software Requirements Specification (IEEE 830 SRS)](#5-prompt-for-ieee-830-srs)

---

## 1. What Files to Upload to Claude

When you start a conversation with Claude to write your Report, PPT, or SRS, upload or paste these files:

| File | What It Contains | Why Claude Needs It |
| :--- | :--- | :--- |
| **`README.md`** | High-level system overview, setup, and features. | General introduction, quickstart, and layout. |
| **`plan.md`** | Complete architectural plan, viva questions, and tech decisions. | Explains *why* decisions were made, security tiers, and viva defense. |
| **`DOCS_PACK_FOR_CLAUDE.md`** *(This file)* | Consolidated specifications, functional requirements, and token formulas. | Provides exact tables, formulas, and prompts. |
| **`PROJECT_EXPLAINED.md`** | Plain-English analogies, workflows, and diagrams. | Helps write the Introduction, Motivation, and Abstract in crisp language. |
| **`src/github_ops_mcp/sandbox.py`** | Path containment and jail logic. | Explains the security mechanism and path traversal protection. |
| **`src/github_ops_mcp/git_wrapper.py` & `gh_wrapper.py`** | Subprocess whitelist and blocked command sets. | Critical for the Security & Guardrails chapter. |
| **`dashboard/usage.py`** | Pricing tables, token estimation, and cumulative metrics. | Critical for the Token Tracking & Cost Analysis chapter. |

---

## 2. Master Project Dossier

### A. Core System Attributes
- **Project Title:** `github-ops-mcp` — Sandboxed Git & GitHub Operations via Model Context Protocol with Real-time AI Token Analytics
- **Primary Language:** Python 3.11+
- **Protocol:** Model Context Protocol (MCP) by Anthropic / Linux Foundation
- **Frameworks:** FastMCP, FastAPI, Uvicorn, Vanilla HTML5/CSS3/JS
- **Transports Supported:** Local `stdio` (Claude Desktop/Code) and Network `HTTP/SSE` (`/mcp` endpoint)
- **Dashboard Host:** `http://127.0.0.1:8501`

### B. Problem Statement & Motivation
- **The Problem:** Modern LLM agents either require risky unrestricted shell access (which can run destructive commands like `git push --force` or `rm -rf`) or require complex personal access token (PAT) management with custom API code that frequently leaks secrets.
- **The Solution:** A sandboxed, read-mostly MCP server operating inside an isolated `./workspace/` directory that executes whitelisted `git` and `gh` subprocesses via `shell=False`. Authentication automatically leverages the existing host `gh auth login` session with zero token storage.
- **The Innovation:** Paired with an interactive glassmorphic web dashboard that supports multi-model AI routing (built-in autonomous agent, Gemini, GPT-4o, Claude 3.5, Groq, Ollama) and tracks prompt/completion token usage and cumulative USD cost in real-time.

### C. Security Architecture (The Guardrail Triad)
1. **Directory Sandboxing (`sandbox.py`):**
   - Every cloned repo lands under `WORKSPACE_ROOT / <owner>__<repo>`.
   - All file and directory operations check `p.relative_to(WORKSPACE_ROOT)`. Any attempt to traverse upward (`../`) raises `ValueError`.
2. **Subprocess Whitelisting (`git_wrapper.py` & `gh_wrapper.py`):**
   - Allowed git subcommands: `clone`, `pull`, `branch`, `checkout`, `status`, `diff`, `log`, `rev-list`, `shortlog`.
   - Blocked flags/commands: `push`, `reset`, `rebase`, `clean`, `--force`, `-f`, `--hard`, `-D`, `-d`, `--delete`.
   - Allowed gh subcommands: `search`, `repo`, `issue`, `pr`, `release`, `api`.
   - Blocked repo mutations: `delete`, `edit`, `create`, `fork`, `archive`, `rename`.
   - All subprocesses use `shell=False` to prevent shell injection.
3. **Response Normalization (`safe_call` decorator):**
   - Every tool execution is wrapped in a decorator returning `{"ok": bool, "data": ..., "error": ...}`.
   - Exceptions (`PermissionError`, `ValueError`, `FileNotFoundError`, `TimeoutExpired`) are mapped into structured error messages without crashing the server.

### D. 25 Tool Specifications
1. **Discovery (3):** `search_repos`, `get_repo_info`, `summarize_readme`
2. **Repo Stats (6):** `get_repo_stats`, `get_contributors`, `get_language_breakdown`, `get_topics`, `get_license`, `get_releases`
3. **Advanced Stats (3):** `get_default_branch_protection`, `get_commit_activity`, `get_network_info`
4. **Composite Super Tool (1):** `generate_repo_summary` (fans out into 7 sub-calls in parallel/sequence to create a 360° dossier)
5. **Setup & Local Operations (2):** `clone_repo`, `pull_latest`
6. **Branches & History (4):** `list_branches`, `checkout_branch`, `list_commits`, `get_file_history`
7. **Comparisons & Diffs (3):** `get_status`, `get_diff`, `compare_branches`
8. **Issues & PRs (3):** `list_open_issues`, `list_pull_requests`, `get_pr_diff`

### E. Token & Cost Accounting Engine
- **Formula:**
  $$\text{Prompt Tokens} = \text{BPE}(P_{\text{user}}) + \text{BPE}(D_{\text{tool\_payload}}) + \text{Overhead}(250)$$
  $$\text{Cost} = \left(\frac{\text{Prompt Tokens}}{1,000,000} \times \text{Rate}_{\text{input}}\right) + \left(\frac{\text{Completion Tokens}}{1,000,000} \times \text{Rate}_{\text{output}}\right)$$
- **Model Pricing Table:**
  - *GPT-4o:* $2.50 / M input, $10.00 / M output
  - *GPT-4o-mini:* $0.15 / M input, $0.60 / M output
  - *Gemini 2.0 Flash:* $0.10 / M input, $0.40 / M output
  - *Claude 3.5 Sonnet:* $3.00 / M input, $15.00 / M output
  - *Groq LLaMA 3.3 70B:* $0.59 / M input, $0.79 / M output
  - *Built-in Smart Agent / Ollama:* $0.00 (Free)

---

## 3. Prompt for Comprehensive Project Report

> **Copy and paste this prompt into Claude:**
>
> *"Act as an expert Software Engineer and Computer Science Professor. Based on the attached files (README.md, plan.md, DOCS_PACK_FOR_CLAUDE.md, and source files), write a complete, academic-quality Project Report for **github-ops-mcp**. Format it in clean Markdown with formal technical tone, containing:*
>
> 1. *Title Page & Executive Summary / Abstract*
> 2. *Introduction (Background, Motivation, Problem Statement, Objectives)*
> 3. *Literature Review & Comparative Analysis (Existing CLI wrappers vs Custom GitHub APIs vs Model Context Protocol)*
> 4. *System Architecture & Design Principles (Guardrail Triad, FastMCP Protocol, Sandboxing Jail, Dual Transports: stdio vs HTTP/SSE)*
> 5. *Functional Modules & Detailed Tool Catalogue (Detailed breakdown of all 25 tools grouped into 8 domains, with the composite `generate_repo_summary` highlighted)*
> 6. *Interactive AI Command Dashboard & Multi-Model Routing (FastAPI backend, Smart Autonomous Agent without API keys, Cloud model integration: Gemini, GPT-4o, Claude, Groq, Ollama)*
> 7. *Token Usage & Cost Accounting Methodology (Formulas, Model pricing table, Prompt vs Completion breakdown, Financial impact analysis)*
> 8. *Security, Guardrails & Threat Modeling (Path traversal prevention, Command whitelisting, Prevention of destructive git/gh operations)*
> 9. *Testing, Verification & Sample Execution Runs (Search, Clone, Summary, Commit History, Token Meter updates)*
> 10. *Viva Defense & Technical Q&A Guide (Top 10 hard questions a professor or interviewer would ask and how to answer them)*
> 11. *Conclusion & Future Roadmap (Caching, Webhooks, Multi-repo workspaces)*
>
> *Use formal diagrams in Mermaid syntax and markdown tables throughout."*

---

## 4. Prompt for Presentation Slides (PPT)

> **Copy and paste this prompt into Claude:**
>
> *"Act as a Senior Tech Lead and Presentation Designer. Based on the attached project files for **github-ops-mcp**, generate a complete slide-by-slide presentation deck (12-14 slides) for an engineering project viva / pitch presentation.*
>
> *For each slide, provide:*
> - **Slide Title**
> - **Visual Layout Concept** (suggest icons, cards, columns, or diagram placement)
> - **Bullet Points (Concise, high-impact)**
> - **Speaker Notes (Exact words to say during the presentation)**
>
> *Slide Deck Outline:*
> 1. *Title Slide: Project Name, Subtitle, Author, Tech Stack Badges*
> 2. *The Problem: Why LLMs struggle with Git/GitHub (Risky shells vs Token leakage)*
> 3. *The Solution: Introducing github-ops-mcp (Bridging AI with MCP)*
> 4. *Core Architectural Principles: Zero-Token Auth, Sandboxed Workspace, Whitelisting*
> 5. *System Architecture Diagram: Data flow from AI Client to Git/GH CLI*
> 6. *The 25 Tools Matrix: 8 functional categories at a glance*
> 7. *The Star Feature: 360° Repo Summary (`generate_repo_summary` dossier)*
> 8. *The AI Command Dashboard: Glassmorphic UI & Real-Time Monitoring*
> 9. *Multi-Model AI Orchestrator: Built-in Smart Agent + Gemini/GPT-4o/Claude/Groq*
> 10. *Live Token & Cost Tracker: Real-time accounting, formulas & financial dashboard*
> 11. *Live Demo Script (2-minute end-to-end walkthrough)*
> 12. *Security & Guardrails Defense (How we prevent destructive actions)*
> 13. *Future Roadmap & Conclusion*
> 14. *Thank You & Q&A Slide"*

---

## 5. Prompt for IEEE 830 SRS

> **Copy and paste this prompt into Claude:**
>
> *"Act as a Lead Systems Architect and Requirements Engineer. Based on the attached files for **github-ops-mcp**, write a complete, industry-standard **Software Requirements Specification (SRS)** adhering to the **IEEE Std 830-1998** format.*
>
> *Include all standard sections:*
> 1. **Introduction**:
>    - *1.1 Purpose*
>    - *1.2 Document Conventions*
>    - *1.3 Intended Audience and Reading Suggestions*
>    - *1.4 Product Scope*
>    - *1.5 References (MCP Specification, Git CLI, GitHub CLI v2)*
> 2. **Overall Description**:
>    - *2.1 Product Perspective (Context diagram in Mermaid)*
>    - *2.2 Product Functions (High-level summary of capabilities)*
>    - *2.3 User Classes and Characteristics*
>    - *2.4 Operating Environment (macOS/Linux/Windows, Python 3.11+, MCP Clients)*
>    - *2.5 Design and Implementation Constraints (Zero plaintext tokens, Subprocess safety, Isolated filesystem)*
>    - *2.6 Assumptions and Dependencies*
> 3. **External Interface Requirements**:
>    - *3.1 User Interfaces (Glassmorphic Web Dashboard, Chat Feed, Token Meters)*
>    - *3.2 Hardware Interfaces*
>    - *3.3 Software Interfaces (Git CLI, GitHub CLI, Claude Desktop, Antigravity)*
>    - *3.4 Communications Interfaces (JSON-RPC 2.0 over stdio, Streamable HTTP/SSE)*
> 4. **System Features & Functional Requirements**:
>    - *Categorized requirements (FR-1 to FR-25) covering Discovery, Stats, Summary, Workspace Management, Branches, Diffs, Issues/PRs, and Token Tracking.*
>    - *Include Stimulus/Response sequences for each functional block.*
> 5. **Non-Functional Requirements (NFRs)**:
>    - *5.1 Performance Requirements (30s command timeout, sub-100ms local diff latency)*
>    - *5.2 Safety & Sandboxing Requirements (Path traversal block, Sandbox containment)*
>    - *5.3 Security Requirements (Destructive command prevention, Zero credential persistence)*
>    - *5.4 Software Quality Attributes (Reliability, Maintainability, Portability)*
> 6. **Other Requirements & Verification Matrix**:
>    - *Traceability Matrix mapping requirements to code modules.*"
