from triage_agent import cli


class Boom:
    def __init__(self):
        self.calls = 0

    def invoke(self, *a, **k):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("rate limit")
        return {"messages": [type("M", (), {"content": "ok"})()]}


def test_loop_survives_errors(monkeypatch, capsys):
    agent = Boom()
    monkeypatch.setattr(cli, "build_agent", lambda model=None: agent)
    inputs = iter(["first", "second", ""])
    monkeypatch.setattr("builtins.input", lambda _="": next(inputs))
    assert cli.main(["--thread-id", "T"]) == 0
    out = capsys.readouterr().out
    assert "Error: RuntimeError" in out and "ok" in out and agent.calls == 2
