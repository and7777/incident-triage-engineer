import pytest
from pydantic import ValidationError

from triage_agent.schemas import TriageReport


def valid_payload(**overrides):
    payload = {
        "severity": "P1",
        "root_cause": "Connection pool is never released in get_user.",
        "affected_files": ["app/db.py"],
        "evidence_snippets": ["QueuePool limit of size 5 overflow 10 reached"],
        "proposed_fix": "Close the session in a finally block in app/db.py.",
        "confidence": 0.8,
        "verdict": "bug",
    }
    payload.update(overrides)
    return payload


def test_valid_report():
    report = TriageReport(**valid_payload())
    assert report.severity == "P1"
    assert report.affected_files == ["app/db.py"]
    assert report.confidence == 0.8
    assert report.verdict == "bug"


def test_bad_severity_rejected():
    with pytest.raises(ValidationError) as exc:
        TriageReport(**valid_payload(severity="P9"))
    assert "severity" in str(exc.value)


@pytest.mark.parametrize("confidence", [-0.1, 1.5])
def test_out_of_range_confidence_rejected(confidence):
    with pytest.raises(ValidationError) as exc:
        TriageReport(**valid_payload(confidence=confidence))
    assert "confidence" in str(exc.value)


def test_no_bug_case_without_fabricated_content():
    """An 'unclear / needs more info' report must not require invented
    files or evidence: empty lists and low confidence must be accepted."""
    report = TriageReport(
        **valid_payload(
            severity="P3",
            root_cause="No defect found; the logs show expected behavior.",
            affected_files=[],
            evidence_snippets=[],
            proposed_fix="No change needed.",
            confidence=0.2,
            verdict="unclear",
        )
    )
    assert report.affected_files == []
    assert report.evidence_snippets == []
    assert report.verdict == "unclear"

def test_verdict_field_accepts_valid_values():
    # "no_bug" must have no affected files, so it needs its own payload.
    report = TriageReport(**valid_payload(verdict="bug"))
    assert report.verdict == "bug"
    report = TriageReport(**valid_payload(verdict="unclear", confidence=0.3))
    assert report.verdict == "unclear"
    report = TriageReport(
        **valid_payload(
            verdict="no_bug", affected_files=[], evidence_snippets=["ok"]
        )
    )
    assert report.verdict == "no_bug"


def test_bug_verdict_without_files_rejected():
    with pytest.raises(ValidationError) as exc:
        TriageReport(
            **valid_payload(verdict="bug", affected_files=[], evidence_snippets=["x"])
        )
    assert "verdict='bug' requires" in str(exc.value)


def test_no_bug_verdict_with_files_rejected():
    with pytest.raises(ValidationError) as exc:
        TriageReport(**valid_payload(verdict="no_bug"))
    assert "contradicts a non-empty affected_files" in str(exc.value)



def test_files_without_evidence_rejected():
    with pytest.raises(ValidationError) as exc:
        TriageReport(**valid_payload(affected_files=["app/db.py"], evidence_snippets=[]))
    assert "evidence_snippets" in str(exc.value)


@pytest.mark.parametrize("confidence", [0.51, 0.95])
def test_high_confidence_with_empty_lists_rejected(confidence):
    with pytest.raises(ValidationError, match="requires at least one of"):
        TriageReport(
            **valid_payload(
                affected_files=[],
                evidence_snippets=[],
                confidence=confidence,
                verdict="no_bug",
            )
        )


def test_no_bug_with_low_confidence_and_empty_lists_accepted():
    report = TriageReport(
        **valid_payload(
            verdict="no_bug", affected_files=[], evidence_snippets=[], confidence=0.4
        )
    )
    assert report.verdict == "no_bug"


@pytest.mark.parametrize("confidence", [0.51, 0.95])
def test_unclear_with_high_confidence_rejected(confidence):
    with pytest.raises(ValidationError, match="contradictory"):
        TriageReport(**valid_payload(verdict="unclear", confidence=confidence))


def test_field_order_reaches_schema():
    props = list(TriageReport.model_json_schema()["properties"])
    assert props.index("evidence_snippets") < props.index("root_cause")
    assert props.index("root_cause") < props.index("verdict")
    assert props.index("verdict") < props.index("confidence")


@pytest.mark.parametrize(
    "field",
    [
        "severity",
        "root_cause",
        "affected_files",
        "evidence_snippets",
        "proposed_fix",
        "confidence",
        "verdict",
    ],
)
def test_missing_required_field_raises(field):
    payload = valid_payload()
    del payload[field]
    with pytest.raises(ValidationError) as exc:
        TriageReport(**payload)
    assert field in str(exc.value)


@pytest.mark.parametrize("confidence", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_confidence_rejected(confidence):
    with pytest.raises(ValidationError):
        TriageReport(**valid_payload(confidence=confidence))
