"""Investigation (read-only) and review-artifact (write) tools for the triage agent.

The write tools only save patch/comment drafts into ``OUTPUT_DIR``.
All tools are confined to a single repository root (``REPO_ROOT``). Listing,
search and file reading never write to disk, skip symlinks that escape the
repo and skip secret-looking files. ``run_pytest`` executes the target repo's
code, so it runs with a minimal environment (no API keys) and bytecode writing
disabled. Outputs are bounded to avoid bloating the LLM context.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from langchain_core.tools import tool
from pydantic import BaseModel, Field

# NOTE: parents[2] assumes running from source (src/triage_agent/tools.py); an
# installed wheel must set TRIAGE_REPO_ROOT explicitly.
REPO_ROOT = Path(
    os.environ.get("TRIAGE_REPO_ROOT", Path(__file__).resolve().parents[2] / "sandbox_repo")
).resolve()

MAX_LIST_ENTRIES = 200
MAX_LINE_WINDOW = 200
MAX_LINE_CHARS = 500
MAX_SEARCH_FILE_BYTES = 1_000_000
MAX_PYTEST_CHARS = 4000
PYTEST_TIMEOUT_S = 60
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache"}


SECRET_NAMES = {
    ".netrc", ".npmrc", ".pypirc", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    "credentials", "credentials.json", "secrets.json", "service-account.json",
}
SECRET_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}


def _is_secret(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in SECRET_NAMES
        or name.startswith(".env")
        or path.suffix.lower() in SECRET_SUFFIXES
    )


def _clip(line: str) -> str:
    line = line.rstrip()
    return line[:MAX_LINE_CHARS] + "…" if len(line) > MAX_LINE_CHARS else line


def _resolve(rel: str) -> Path:
    """Resolve ``rel`` inside REPO_ROOT, rejecting paths that escape it."""
    p = (REPO_ROOT / rel).resolve()
    if p != REPO_ROOT and REPO_ROOT not in p.parents:
        raise ValueError(f"Path '{rel}' is outside the repository.")
    return p


def _iter_files(base: Path) -> Iterator[Path]:
    """Yield regular, non-secret files that really live inside REPO_ROOT."""
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            f = Path(dirpath) / name
            if _is_secret(f):
                continue
            real = f.resolve()
            if REPO_ROOT not in real.parents or not real.is_file():
                continue  # symlink escaping the repo, or broken link
            yield f


def _truncate(text: str, limit: int) -> str:
    """Keep the tail (pytest summaries live at the end) when over the limit."""
    if len(text) <= limit:
        return text
    return f"... [truncated {len(text) - limit} chars] ...\n" + text[-limit:]


@tool
def list_repo_files(subdir: str = ".") -> str:
    """List files in the repository under a subdirectory (recursive).

    Args:
        subdir: Directory relative to the repo root. Defaults to the root ".".

    Returns:
        Newline-separated relative file paths (capped), or an error message.
    """
    try:
        base = _resolve(subdir)
    except ValueError as e:
        return f"Error: {e}"
    if not base.is_dir():
        return f"Error: '{subdir}' is not a directory."

    files: list[str] = []
    for i, f in enumerate(_iter_files(base)):
        if i >= MAX_LIST_ENTRIES:
            files.append(f"... [truncated at {MAX_LIST_ENTRIES} entries]")
            break
        files.append(str(f.relative_to(REPO_ROOT)))
    return "\n".join(files) if files else "(no files)"


class SearchCodeInput(BaseModel):
    query: str = Field(min_length=1, description="Literal text to search for (case-insensitive).")
    max_results: int = Field(default=10, ge=1, le=50, description="Maximum matches to return (1-50).")


@tool(args_schema=SearchCodeInput)
def search_code(query: str, max_results: int = 10) -> str:
    """Search the repository for a literal string (case-insensitive).

    Returns up to ``max_results`` matches formatted as ``path:line: text``.
    """
    needle = query.lower()
    results: list[str] = []
    for f in _iter_files(REPO_ROOT):
        try:
            if f.stat().st_size > MAX_SEARCH_FILE_BYTES:
                continue
            with f.open("r", encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, 1):
                    if needle in line.lower():
                        text = _clip(line.strip())
                        results.append(f"{f.relative_to(REPO_ROOT)}:{lineno}: {text}")
                        if len(results) >= max_results:
                            return "\n".join(results)
        except (UnicodeDecodeError, OSError):
            continue  # skip binary/unreadable files
    return "\n".join(results) if results else f"No matches for '{query}'."


@tool
def read_file_lines(path: str, start_line: int, end_line: int) -> str:
    """Read a bounded, 1-indexed inclusive line window from a file.

    The window is capped at 200 lines to keep context small; request further
    windows if you need more.

    Args:
        path: File path relative to the repo root.
        start_line: First line to read (1-indexed).
        end_line: Last line to read (inclusive).
    """
    try:
        p = _resolve(path)
    except ValueError as e:
        return f"Error: {e}"
    if not p.is_file():
        return f"Error: '{path}' is not a file."
    if _is_secret(p):
        return f"Error: '{path}' looks like a secret file and cannot be read."
    if start_line < 1 or end_line < start_line:
        return "Error: require 1 <= start_line <= end_line."

    capped = end_line - start_line + 1 > MAX_LINE_WINDOW
    if capped:
        end_line = start_line + MAX_LINE_WINDOW - 1

    out: list[str] = []
    try:
        with p.open("r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                if lineno < start_line:
                    continue
                if lineno > end_line:
                    break
                out.append(f"{lineno}: {_clip(line)}")
    except (UnicodeDecodeError, OSError) as e:
        return f"Error reading '{path}': {e}"
    if not out:
        return f"No lines in range {start_line}-{end_line} (file is shorter)."
    note = ""
    if capped:
        last = start_line + len(out) - 1
        note = f"\n[window capped at {MAX_LINE_WINDOW} lines; last line read: {last}]"
    return "\n".join(out) + note


def _as_text(data: str | bytes | None) -> str:
    if data is None:
        return ""
    return data.decode(errors="replace") if isinstance(data, bytes) else data


@tool
def run_pytest(test_path: str = "") -> str:
    """Run pytest inside the repository and return truncated output.

    Runs the target repo's own tests with a minimal environment (no API keys).

    Args:
        test_path: Optional test file/dir/node id relative to the repo root.
            Empty runs the whole suite.
    """
    args = [
        sys.executable, "-m", "pytest", "-q", "--tb=short", "--no-header",
        "-p", "no:cacheprovider",
        f"--rootdir={REPO_ROOT}", f"--confcutdir={REPO_ROOT}",
    ]
    ini = REPO_ROOT / "pytest.ini"
    if ini.is_file():
        args += ["-c", str(ini)]
    if test_path:
        if test_path.startswith(("-", "@")):
            return "Error: test_path must not be an option or @file."
        try:
            _resolve(test_path.split("::", 1)[0])
        except ValueError as e:
            return f"Error: {e}"
        args.append(test_path)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    try:
        proc = subprocess.run(
            args, cwd=REPO_ROOT, env=env, capture_output=True, text=True,
            timeout=PYTEST_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired as e:
        partial = (_as_text(e.stdout) + _as_text(e.stderr)).strip()
        return (
            f"Error: pytest timed out after {PYTEST_TIMEOUT_S}s.\n"
            f"Partial output:\n{_truncate(partial or '(none)', MAX_PYTEST_CHARS)}"
        )
    output = (proc.stdout + proc.stderr).strip() or "(no output)"
    return f"exit_code={proc.returncode}\n{_truncate(output, MAX_PYTEST_CHARS)}"


READ_TOOLS = [list_repo_files, search_code, read_file_lines, run_pytest]

# ---------------------------------------------------------------------------
# Write/action tools. They never modify the target repo and never reach the
# network: they only write artifacts into OUTPUT_DIR for a human to review.
# Human-in-the-loop gating is added later by middleware.
# ---------------------------------------------------------------------------

OUTPUT_DIR = Path(
    os.environ.get("TRIAGE_OUTPUT_DIR", Path(__file__).resolve().parents[2] / "triage_output")
).resolve()
MAX_DIFF_CHARS = 50_000
MAX_COMMENT_CHARS = 65_000  # GitHub's comment limit is 65536


def _diff_paths(diff: str) -> list[str]:
    """Extract target paths from the file headers of a unified diff.

    A header is a ``--- `` line, immediately followed by a ``+++ `` line and
    then an ``@@`` hunk line. This avoids misreading removed/added content
    lines such as ``-- comment`` (shown as ``--- comment``) inside a hunk.
    """
    lines = diff.splitlines()
    paths: list[str] = []
    for i in range(len(lines) - 2):
        if (
            lines[i].startswith("--- ")
            and lines[i + 1].startswith("+++ ")
            and lines[i + 2].startswith("@@")
        ):
            for raw in (lines[i], lines[i + 1]):
                name = raw[4:].split("\t", 1)[0].strip()
                if name == "/dev/null":
                    continue
                if name.startswith(("a/", "b/")):
                    name = name[2:]
                paths.append(name)
    return paths


def _write_unique(directory: Path, stem: str, suffix: str, text: str) -> Path:
    """Write ``text`` to a new file, never overwriting (atomic ``x`` mode)."""
    directory.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        out = directory / (f"{stem}{suffix}" if n == 1 else f"{stem}.{n}{suffix}")
        try:
            with out.open("x", encoding="utf-8") as fh:
                fh.write(text if text.endswith("\n") else text + "\n")
            return out
        except FileExistsError:
            n += 1


@tool
def propose_patch(path: str, diff: str) -> str:
    """Save a proposed fix as a unified-diff patch file for human review.

    Does NOT modify the repository; it only writes a ``.patch`` file.

    Args:
        path: Repo-relative path of the main file the patch changes.
        diff: The patch in unified diff format (``--- a/<path>`` / ``+++ b/<path>``).

    Returns:
        The patch file location, or an error message.
    """
    try:
        target = _resolve(path)
    except ValueError as e:
        return f"Error: {e}"
    if target.is_dir():
        return f"Error: '{path}' is a directory, not a file."
    if _is_secret(target):
        return f"Error: '{path}' looks like a secret file and cannot be patched."
    if not diff.strip():
        return "Error: diff is empty."
    if len(diff) > MAX_DIFF_CHARS:
        return f"Error: diff exceeds {MAX_DIFF_CHARS} characters."
    if "@@" not in diff:
        return "Error: diff must be in unified format with at least one '@@' hunk."
    paths = _diff_paths(diff)
    if not paths:
        return "Error: diff has no '---'/'+++' file headers."
    resolved: set[Path] = set()
    for name in paths:
        try:
            p = _resolve(name)
        except ValueError as e:
            return f"Error: diff header path invalid: {e}"
        if _is_secret(p):
            return f"Error: diff touches secret file '{name}'."
        resolved.add(p)
    if target not in resolved:
        return f"Error: diff headers do not reference '{path}'."
    rel = target.relative_to(REPO_ROOT).as_posix()
    out = _write_unique(OUTPUT_DIR / "patches", rel.replace("/", "__"), ".patch", diff)
    return f"Patch for '{rel}' saved to {out} (not applied)."


class DraftCommentInput(BaseModel):
    issue_id: int = Field(ge=1, description="GitHub issue or PR number (positive integer).")
    body: str = Field(description="Markdown comment text.")


@tool(args_schema=DraftCommentInput)
def draft_github_comment(issue_id: int, body: str) -> str:
    """Save a draft GitHub issue comment for human review. Nothing is posted.

    Args:
        issue_id: The GitHub issue or PR number (positive integer).
        body: Markdown comment text.

    Returns:
        The draft file location, or an error message.
    """
    if not body.strip():
        return "Error: body is empty."
    if len(body) > MAX_COMMENT_CHARS:
        return f"Error: body exceeds {MAX_COMMENT_CHARS} characters."
    out = _write_unique(OUTPUT_DIR / "comments", f"issue_{issue_id}", ".md", body)
    return f"Draft comment for issue #{issue_id} saved to {out} (not posted)."


WRITE_TOOLS = [propose_patch, draft_github_comment]
TOOLS = READ_TOOLS + WRITE_TOOLS
