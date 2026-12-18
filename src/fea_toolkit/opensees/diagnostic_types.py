"""Result containers for the static-failure diagnostic — ops-free.

``Finding`` and :class:`AnalysisDiagnostic` are the payload
:func:`~fea_toolkit.opensees.diagnostics.diagnose_static_failure` produces and
the ``diagnose`` verb renders.  They are pure data (no OpenSees import), so the
out-of-process driver can serialise them and
:mod:`fea_toolkit.opensees.delegate` can rebuild them in the "separate" build
without importing ``openseespy`` — the one place both sides of the process
boundary may touch without a solver present.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["AnalysisDiagnostic", "Finding"]


@dataclass
class Finding:
    """A single diagnosed problem, with a code, severity and recommendation."""

    code: str  # e.g. "A1" .. "C3"
    severity: str  # "CRITICAL" | "WARNING" | "INFO"
    title: str  # short headline
    detail: str  # what was found, with the offending node/section ids
    recommendation: str  # what to change


@dataclass
class AnalysisDiagnostic:
    """The full read-only assessment produced by the static-failure diagnostic."""

    mode: str  # "failed" | "ill_conditioned"
    findings: list[Finding] = field(default_factory=list)
    summary: str = ""

    def render(self) -> str:
        """Render the findings as a plain-text report."""
        if not self.findings:
            return f"{self.summary} (no issues found)"
        lines = [self.summary, ""]
        for f in self.findings:
            lines.append(f"{f.severity:8} {f.code}: {f.title}")
            lines.append(f"            {f.detail}")
            lines.append(f"            → {f.recommendation}")
            lines.append("")
        return "\n".join(lines).rstrip()

    def to_table_rows(self) -> list[dict[str, str]]:
        """Flatten the findings into rows a ``Table`` verb can render."""
        return [
            {
                "Code": f.code,
                "Severity": f.severity,
                "Issue": f.title,
                "Detail": f.detail,
                "Recommendation": f.recommendation,
            }
            for f in self.findings
        ]
