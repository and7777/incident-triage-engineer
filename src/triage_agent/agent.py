"""v1 triage agent: ``create_agent`` + tools + structured output + memory."""

from __future__ import annotations

import os

from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver

from triage_agent.schemas import TriageReport
from triage_agent.tools import TOOLS

DEFAULT_MODEL = "openai:gpt-4o-mini"

SYSTEM_PROMPT = """\
You are an incident triage engineer. Given a bug report, failing test or log, \
find out whether there is a defect in the repository and why.

Rules:
- Investigate with the read-only tools (list_repo_files, search_code, \
read_file_lines, run_pytest) before concluding. Never guess file paths.
- Quote evidence verbatim from tool output and cite exact file:line.
- Never touch secret files (.env, keys, credentials).
- propose_patch and draft_github_comment only save files for human review; \
use them only when the user asks for a patch or a comment, and never claim a \
fix was applied, tested or a comment was posted.
- On follow-up questions, reuse what you already learned in this conversation \
and only call tools if new evidence is needed.
- Your final answer must be a TriageReport."""


def build_agent(model=None, checkpointer=None):
    """Build the v1 agent. ``model`` may be a model id string or a chat model."""
    return create_agent(
        model=model or os.environ.get("TRIAGE_MODEL", DEFAULT_MODEL),
        tools=TOOLS,
        system_prompt=SYSTEM_PROMPT,
        response_format=TriageReport,
        checkpointer=checkpointer or InMemorySaver(),
    )
