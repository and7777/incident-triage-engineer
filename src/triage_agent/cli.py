"""Interactive CLI: ``python -m triage_agent.cli --thread-id INC-1``.

Each line you type is a turn on the same thread, so follow-up questions keep
the incident's context (memory lasts only while this process runs; a thread
id cannot be resumed after exit). Exit with an empty line, ``exit`` or Ctrl-D.
"""

from __future__ import annotations

import argparse
import uuid

from dotenv import load_dotenv

# Load .env before importing triage_agent: its modules read TRIAGE_* settings
# at import time.
load_dotenv()

from triage_agent.agent import build_agent  # noqa: E402


def ask(agent, thread_id: str, text: str) -> str:
    result = agent.invoke(
        {"messages": [{"role": "user", "content": text}]},
        config={"configurable": {"thread_id": thread_id}},
    )
    report = result.get("structured_response")
    if report is not None:
        return report.model_dump_json(indent=2)
    return str(result["messages"][-1].content)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triage_agent.cli", description=__doc__)
    parser.add_argument("--thread-id", default=None, help="Conversation id for this run (default: random). Memory is in-process only; it cannot be resumed after exit.")
    parser.add_argument("--model", default=None, help="Model id, e.g. openai:gpt-4o-mini.")
    parser.add_argument("message", nargs="?", help="Optional first message; otherwise prompt.")
    args = parser.parse_args(argv)

    thread_id = args.thread_id or str(uuid.uuid4())
    agent = build_agent(model=args.model)
    print(f"thread: {thread_id}  (empty line or 'exit' to quit)")

    pending = args.message
    while True:
        if pending is None:
            try:
                pending = input("you> ").strip()
            except EOFError:
                break
        if not pending or pending.lower() in {"exit", "quit"}:
            break
        try:
            print(ask(agent, thread_id, pending))
        except KeyboardInterrupt:
            print("\n(interrupted)")
        except Exception as e:  # keep the session (and its memory) alive
            print(f"Error: {type(e).__name__}: {e}")
        pending = None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
