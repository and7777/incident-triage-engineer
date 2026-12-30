from typing import Literal

from pydantic import BaseModel, Field, model_validator


class TriageReport(BaseModel):
    """Structured triage result.

    FIELD ORDER MATTERS: model_json_schema() preserves declaration order in
    `properties` and `required`, and structured output is generated token by
    token in that order. Fields are therefore ordered evidence -> reasoning ->
    conclusion -> consequences, so each field is conditioned on the ones the
    model has already written.
    """

    evidence_snippets: list[str] = Field(
        description=(
            "Verbatim excerpts (log lines, stack trace frames, or code) copied "
            "exactly from tool output that support the root cause. Do not "
            "paraphrase or fabricate. Empty if you found nothing relevant."
        )
    )
    affected_files: list[str] = Field(
        description=(
            "Repo-relative paths of files containing the bug, e.g. app/db.py. "
            "Only include paths you actually saw in tool output; never guess or "
            "invent paths. Must be empty when there is no bug."
        )
    )
    root_cause: str = Field(
        description=(
            "One or two sentences explaining WHY the failure happens (the "
            "underlying defect), not just the symptom. Must be supported by the "
            "evidence_snippets; do not speculate beyond what you observed. If "
            "there is no defect, explain why the behavior is correct."
        )
    )
    verdict: Literal["bug", "no_bug", "unclear"] = Field(
        description=(
            "Your overall assessment, based on the evidence and root_cause "
            "above.\n"
            "- 'bug': the root cause is a defect in the code and you can "
            "name the affected files.\n"
            "- 'no_bug': the observed behavior is correct (a false alarm); "
            "affected_files must be empty.\n"
            "- 'unclear': you cannot determine whether it is a bug."
        )
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
        description=(
            "Your estimated probability (0.0-1.0) that your VERDICT is "
            "correct. For 'bug': that root_cause and affected_files are "
            "right. For 'no_bug': that there is truly no defect. For "
            "'unclear': must be 0.5 or lower, since you are saying you cannot "
            "tell. Use >=0.8 only when the evidence directly shows it in code "
            "you read. Use 0.4-0.7 when inferred from logs without seeing the "
            "code. Use <0.4 when evidence is missing or conflicting."
        ),
    )
    severity: Literal["P0", "P1", "P2", "P3"] = Field(
        description=(
            "Impact of the incident. P0: outage or data loss affecting all users. "
            "P1: major feature broken for many users. P2: partial or degraded "
            "behavior with a workaround. P3: minor or cosmetic issue. Use P3 "
            "when verdict is 'no_bug'."
        )
    )
    proposed_fix: str = Field(
        description=(
            "Plain-English PROSE (1-3 sentences) describing the minimal change "
            "that would resolve the root cause, referencing files in "
            "affected_files. Not a diff, not a code block, not a shell command. "
            "Do not claim it has been applied or tested. If there is no bug, "
            "say 'No change needed.'"
        )
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> "TriageReport":
        # Only logically impossible combinations are rejected, because a
        # rejected output means a failed run.
        if self.affected_files and not self.evidence_snippets:
            raise ValueError(
                "affected_files is non-empty but evidence_snippets is empty: "
                "every claimed file must be backed by verbatim evidence"
            )
        if (
            self.confidence > 0.5
            and not self.affected_files
            and not self.evidence_snippets
        ):
            raise ValueError(
                "confidence > 0.5 requires at least one of affected_files or "
                "evidence_snippets; lower the confidence or provide support"
            )
        if self.verdict == "bug" and not self.affected_files:
            raise ValueError(
                "verdict='bug' requires at least one entry in affected_files; "
                "use verdict='unclear' if you cannot locate the defect"
            )
        if self.verdict == "no_bug" and self.affected_files:
            raise ValueError(
                "verdict='no_bug' contradicts a non-empty affected_files; "
                "use verdict='unclear' if you are unsure"
            )
        if self.verdict == "unclear" and self.confidence > 0.5:
            raise ValueError(
                "verdict='unclear' with confidence > 0.5 is contradictory: "
                "you cannot be confident that you cannot tell"
            )
        return self
