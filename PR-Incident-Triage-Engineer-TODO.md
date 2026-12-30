# PR & Incident Triage Engineer — Project TODO

Phased TODO across the full Agent Development Lifecycle (**Build → Test → Deploy → Monitor**).

---

## Phase 0: Project Setup & Target Sandbox Repo
*Goal: Have a clean Python environment and a safe target repo with seeded bugs so your agent has real work to investigate.*

- [ ] Initialize Python project (`uv` or `poetry`, Python 3.11+, `pyproject.toml`, `.gitignore`, `.env.example`)
- [ ] Install core dependencies: `langchain`, `deepagents`, `langsmith`, `pydantic`, `pytest`, `python-dotenv`
- [ ] Configure LangSmith tracing env vars (`LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT="pr-triage-engineer"`)
- [ ] Create a small `sandbox_repo/` fixture (e.g., a tiny FastAPI or Python CLI app with 5–8 intentional, realistic bugs: off-by-one, missing null check, broken SQL/filter, wrong HTTP status, failing `pytest` cases)
- [ ] Create project folder structure:
  - `src/triage_agent/tools.py`
  - `src/triage_agent/schemas.py`
  - `src/triage_agent/agent.py`
  - `src/triage_agent/deep_agent.py`
  - `evals/dataset.py`, `evals/evaluators.py`, `evals/run_eval.py`
  - `AGENTS.md` and `skills/`

---

## Phase 1: Core Agent — Build (`create_agent` + Python Fundamentals)
*Goal: A working single-loop triage agent with typed tools, structured output, and multi-turn memory.*

- [x] **Define Pydantic output schemas (`schemas.py`):**
  - [x] `TriageReport(BaseModel)` with `evidence_snippets: list[str]`, `affected_files: list[str]`, `root_cause: str`, `verdict: Literal["bug", "no_bug", "unclear"]`, `confidence: float` (`Field(ge=0.0, le=1.0)`), `severity: Literal["P0", "P1", "P2", "P3"]`, `proposed_fix: str`
  - [x] Field order is deliberate (evidence → reasoning → conclusion → consequences) because structured output is generated in schema order
  - [x] `model_validator` rejects inconsistent combinations (e.g. `bug` without `affected_files`, `unclear` with confidence > 0.5)
- [x] **Build read-only investigation `@tool`s (`tools.py`):**
  - [x] `list_repo_files(subdir: str = ".") -> str` (with clear docstring + type hints)
  - [x] `search_code(query: str, max_results: int = 10) -> str` (using `args_schema` Pydantic model with `ge=1, le=50`)
  - [x] `read_file_lines(path: str, start_line: int, end_line: int) -> str` (bounded line window to prevent context bloat!)
  - [x] `run_pytest(test_path: str = "") -> str` (returns truncated test output)
- [x] **Build write/action `@tool`s (gated later by middleware):**
  - [x] `propose_patch(path: str, diff: str) -> str` (writes a patch file or applies to a scratch branch)
  - [x] `draft_github_comment(issue_id: int, body: str) -> str`
- [x] **Assemble v1 agent (`agent.py`):**
  - [x] Wire `create_agent(model=..., tools=..., system_prompt=..., response_format=TriageReport, checkpointer=InMemorySaver())`
  - [x] Add a CLI entrypoint (`python -m triage_agent.cli`) that accepts `--thread-id` and supports multi-turn follow-up questions on the same incident
- [ ] **Verify in LangSmith:** Run 2–3 manual bug reports and inspect the trace tree (tool calls, latency, token counts)

---

## Phase 2: Safety, Memory & Scale-Up (`middleware` + `deepagents`)
*Goal: Add production guardrails, prevent context bloat, and handle large multi-file investigations.*

- [ ] **Add Middleware to `create_agent`:**
  - [ ] `HumanInTheLoopMiddleware` to pause and require explicit user approval before `propose_patch` or `draft_github_comment` executes
  - [ ] `SummarizationMiddleware` (or custom `before_model` / `wrap_tool_call` hook) to cap oversized tool outputs before they bloat input tokens
- [ ] **Add Cross-Thread Long-Term Memory (`store`):**
  - [ ] Store recurring repo conventions / past incident postmortems in a `Store` so new threads recall known flaky tests or architecture notes
- [ ] **Upgrade to `deepagents` (`deep_agent.py`):**
  - [ ] Use `create_deep_agent(...)` with built-in planning (`TodoListMiddleware`) for multi-step incident investigations
  - [ ] Add a specialized **Log & Code Researcher subagent** so noisy grep/log searches happen in an isolated context window
  - [ ] Offload full investigation reports and raw stack traces to the **virtual filesystem** (`/reports/incident_<id>.md`) and return only concise summaries to the main agent
- [ ] **Separate Instructions (`AGENTS.md` vs. `SKILL.md`):**
  - [ ] Put always-on repo/coding rules in `AGENTS.md` (e.g., "Never edit `.env`, always cite exact `file:line`")
  - [ ] Put specialized workflows in on-demand `SKILL.md` files (e.g., `skills/sql-regression/SKILL.md`, `skills/ci-failure/SKILL.md`)
- [ ] **Sandboxing (stretch goal for portfolio polish):**
  - [ ] Run `run_pytest` / untrusted patch checks inside a container or microVM sandbox with explicit read/write path rules

---

## Phase 3: Systematic Evaluation — Test (LangSmith `evaluate()`)
*Goal: Prove quantitatively that your agent works and that v2 beats v1 without regressions.*

- [ ] **Create a Golden Dataset (`evals/dataset.py`):**
  - [ ] Curate 15–20 incident/PR test cases (inputs: issue description + repo path; reference outputs: expected `affected_files`, expected `severity`, key root-cause facts)
  - [ ] Include edge cases: red-herring stack traces, multi-file bugs, and "not a bug / needs more info" cases
  - [ ] Upload dataset to LangSmith via `Client().create_dataset(...)`
- [ ] **Implement Code-Based Evaluators (`evals/evaluators.py`):**
  - [ ] `valid_schema`: checks `TriageReport` parsed cleanly with valid fields
  - [ ] `cited_files_exist`: deterministically checks every file in `affected_files` actually exists in `sandbox_repo` (catches hallucinated paths!)
  - [ ] `expected_file_recall`: checks whether the true buggy file was identified
  - [ ] `tool_efficiency`: checks tool-call count / token budget didn't spiral
- [ ] **Implement & Align an LLM-as-Judge Evaluator:**
  - [ ] Write a rubric scoring `root_cause_groundedness` (0–1) against the reference root cause and actual tool outputs
  - [ ] Manually grade 10–15 agent outputs yourself, compare against the LLM judge, and refine the rubric + few-shot examples until aligned
- [ ] **Run & Compare Experiments (`evals/run_eval.py`):**
  - [ ] Experiment 1: Baseline `create_agent` (Prompt v1)
  - [ ] Experiment 2: Improved prompt + bounded `read_file_lines` (Prompt v2)
  - [ ] Experiment 3: `deepagents` with subagent + virtual filesystem
  - [ ] Inspect per-example regressions (don't trust averages alone!) and add any newly discovered failure modes back into the dataset

---

## Phase 4: Productionization — Deploy (LangSmith Agent Server)
*Goal: Serve the graph cleanly with configuration separation, durability, and security.*

- [ ] Add `langgraph.json` defining your compiled graph(s)
- [ ] Swap `InMemorySaver` for durable checkpoint storage in deployment config
- [ ] Create **two Assistants** on the same deployed graph (no duplicate code/revisions):
  - [ ] `quick-triage` (fast/cheap model, concise prompt, read-only)
  - [ ] `deep-investigator` (stronger model, subagent delegation enabled)
- [ ] Configure **Secrets** via environment variables / deployment secrets (verify zero keys appear in code, logs, or traces)
- [ ] Add **Authentication + Authorization** hooks (verify caller identity AND scope `thread_id` access so User A cannot read User B's incident threads)
- [ ] Test deploying locally with `langgraph dev` (or to LangSmith Agent Server) and invoking via the LangGraph SDK

---

## Phase 5: Observability — Monitor (LangSmith Production Loop)
*Goal: Catch quality drops, cost spikes, and unknown failure modes after launch.*

- [ ] **Traces & Threads:** Ensure every multi-turn triage session passes a consistent `thread_id` and custom metadata (`repo_name`, `assistant_type`, `severity`)
- [ ] **Cost & Latency Tracking:** Build a LangSmith dashboard view breaking down token spend and P95 latency per assistant and per tool
- [ ] **Online Evals:** Attach an automated Online Eval on live production traces (e.g., hallucinated file-path check + groundedness score)
- [ ] **Insights:** Run **Insights** over a batch of simulated production traffic to cluster recurring user intents and failure themes
- [ ] **Alerting:** Configure alerts for error-rate spikes, latency > threshold, or Online Eval score drops — and document how production failures get added back to the Phase 3 regression dataset

---

## Phase 6: Portfolio Packaging (What Makes Hiring Managers Care)
*Goal: Make the repo scannable in 60 seconds and unmistakably senior-level.*

- [ ] **Write a crisp `README.md` containing:**
  - [ ] Architecture diagram (ASCII or Mermaid showing `deepagents`, subagent, virtual filesystem, HITL middleware, and LangSmith loop)
  - [ ] **Evaluation Results Table** comparing v1 vs. v2 vs. `deepagents` (accuracy, hallucinated-path rate, avg tokens, avg latency)
  - [ ] Screenshots of a real **LangSmith trace** and **experiment diff**
  - [ ] Clear quickstart (`uv sync`, `.env.example`, one-command demo + one-command `run_eval.py`)
- [ ] Record a 60–90 second terminal/UI demo GIF showing: incident input → tool investigation → HITL pause/approval → structured `TriageReport`
- [ ] Add unit tests (`pytest`) for all tools and code-based evaluators + a GitHub Actions CI workflow
