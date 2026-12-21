import pytest
from pydantic import ValidationError

from triage_agent import tools


@pytest.fixture(autouse=True)
def repo(tmp_path, monkeypatch):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "db.py").write_text("\n".join(f"line {i}" for i in range(1, 501)))
    (tmp_path / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    monkeypatch.setattr(tools, "REPO_ROOT", tmp_path.resolve())
    return tmp_path


def test_list_files():
    assert "app/db.py" in tools.list_repo_files.invoke({})
    assert "outside" in tools.list_repo_files.invoke({"subdir": ".."})


def test_search_code_bounds():
    assert "app/db.py:7: line 7" in tools.search_code.invoke({"query": "line 7", "max_results": 1})
    for bad in (0, 51):
        with pytest.raises(ValidationError):
            tools.search_code.invoke({"query": "x", "max_results": bad})


def test_read_file_lines_window_and_escape():
    out = tools.read_file_lines.invoke({"path": "app/db.py", "start_line": 1, "end_line": 1000})
    assert "capped" in out and out.count("\n") <= tools.MAX_LINE_WINDOW
    assert "outside" in tools.read_file_lines.invoke({"path": "../x", "start_line": 1, "end_line": 2})


def test_run_pytest():
    out = tools.run_pytest.invoke({"test_path": "test_ok.py"})
    assert "exit_code=0" in out and "1 passed" in out


def test_symlink_escape_not_searched_or_listed(repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"
    outside.write_text("TOPSECRET")
    (repo / "link.txt").symlink_to(outside)
    assert "No matches" in tools.search_code.invoke({"query": "TOPSECRET"})
    assert "link.txt" not in tools.list_repo_files.invoke({})
    assert "outside" in tools.read_file_lines.invoke({"path": "link.txt", "start_line": 1, "end_line": 1})


def test_secret_files_hidden(repo):
    (repo / ".env").write_text("API_KEY=abc123")
    (repo / "k.pem").write_text("abc123")
    assert "No matches" in tools.search_code.invoke({"query": "abc123"})
    listing = tools.list_repo_files.invoke({})
    assert ".env" not in listing and "k.pem" not in listing
    assert "secret" in tools.read_file_lines.invoke({"path": ".env", "start_line": 1, "end_line": 1})


def test_large_files_skipped(repo):
    (repo / "big.log").write_text("needle\n" + "x" * (tools.MAX_SEARCH_FILE_BYTES + 1))
    assert "No matches" in tools.search_code.invoke({"query": "needle"})


def test_long_lines_marked_and_cap_note_uses_last_line(repo):
    (repo / "long.txt").write_text("a" * 600 + "\nshort\n")
    out = tools.read_file_lines.invoke({"path": "long.txt", "start_line": 1, "end_line": 1})
    assert out.endswith("…")
    out = tools.read_file_lines.invoke({"path": "long.txt", "start_line": 1, "end_line": 1000})
    assert "last line read: 2" in out
    assert "…" in tools.search_code.invoke({"query": "aaa"})


@pytest.mark.parametrize("bad", ["-x", "@args.txt", "../x.py", "/etc/passwd"])
def test_run_pytest_rejects_bad_paths(bad):
    assert tools.run_pytest.invoke({"test_path": bad}).startswith("Error")


def test_run_pytest_env_is_scrubbed(repo, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-leak")
    (repo / "test_env.py").write_text(
        "import os\ndef test_env():\n    assert 'OPENAI_API_KEY' not in os.environ\n"
        "    assert os.environ['PYTHONDONTWRITEBYTECODE'] == '1'\n"
    )
    assert "1 passed" in tools.run_pytest.invoke({"test_path": "test_env.py"})


def test_run_pytest_timeout_returns_partial(repo, monkeypatch):
    monkeypatch.setattr(tools, "PYTEST_TIMEOUT_S", 2)
    (repo / "test_hang.py").write_text("import time\ndef test_hang():\n    time.sleep(30)\n")
    assert "timed out" in tools.run_pytest.invoke({"test_path": "test_hang.py"})


def test_run_pytest_ignores_outer_conftest(repo):
    (repo.parent / "conftest.py").write_text("raise RuntimeError('outer conftest loaded')")
    try:
        assert "1 passed" in tools.run_pytest.invoke({"test_path": "test_ok.py"})
    finally:
        (repo.parent / "conftest.py").unlink()
