"""Pure report formatters (Markdown and SARIF 2.1.0) for ReviewResult."""

from __future__ import annotations

from typing import Any

from app.schemas import ReviewResult, Severity

SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/"
    "Schemata/sarif-schema-2.1.0.json"
)

_SARIF_LEVEL_MAP: dict[Severity, str] = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
    "info": "note",
}


def to_markdown(result: ReviewResult, filename: str = "snippet.py") -> str:
    """Format a ReviewResult as a readable Markdown report."""
    lines: list[str] = [f"# Code Review Report — `{filename}`", ""]

    if result.degraded:
        failed = ", ".join(result.failed_agents) if result.failed_agents else "unknown"
        lines.extend(
            [
                f"> **Partial review (degraded):** The following agent(s) did not complete: `{failed}`.",
                "",
            ]
        )

    if result.summary:
        lines.extend(["## Summary", "", result.summary, ""])

    lines.extend(
        [
            "## Counts",
            "",
            f"- **Total findings:** {len(result.findings)}",
            f"- **By severity:** {result.counts_by_severity}",
            f"- **By category:** {result.counts_by_category}",
            "",
            "## Findings",
            "",
        ]
    )

    if not result.findings:
        lines.append("No issues found.")
        return "\n".join(lines) + "\n"

    for item in result.findings:
        if item.line_start:
            loc = (
                f"Lines {item.line_start}-{item.line_end}"
                if item.line_end and item.line_end != item.line_start
                else f"Line {item.line_start}"
            )
        else:
            loc = "File-level"

        lines.extend(
            [
                f"### [{item.severity.upper()}] {item.title}",
                "",
                f"- **Category:** {item.category} · **Location:** {loc} · **Source:** {item.source}",
                "",
                item.description,
                "",
                f"**Suggestion:** {item.suggestion}",
                "",
            ]
        )
        if item.fixed_code:
            lines.extend(["```", item.fixed_code, "```", ""])

    return "\n".join(lines)


def to_sarif(result: ReviewResult, filename: str = "snippet.py") -> dict[str, Any]:
    """Format a ReviewResult as a SARIF 2.1.0 dictionary."""
    rules_by_id: dict[str, dict[str, Any]] = {}
    sarif_results: list[dict[str, Any]] = []

    for item in result.findings:
        rule_id = f"{item.category}/{item.id}"
        if rule_id not in rules_by_id:
            rules_by_id[rule_id] = {
                "id": rule_id,
                "name": item.category,
                "shortDescription": {"text": item.title},
                "fullDescription": {"text": item.description},
                "properties": {"category": item.category, "source": item.source},
            }

        region: dict[str, int] = {}
        if item.line_start is not None and item.line_start >= 1:
            region["startLine"] = item.line_start
            if item.line_end is not None and item.line_end >= item.line_start:
                region["endLine"] = item.line_end

        physical_location: dict[str, Any] = {
            "artifactLocation": {"uri": filename},
        }
        if region:
            physical_location["region"] = region

        sarif_results.append(
            {
                "ruleId": rule_id,
                "level": _SARIF_LEVEL_MAP.get(item.severity, "note"),
                "message": {"text": f"{item.title} — {item.suggestion}"},
                "locations": [{"physicalLocation": physical_location}],
            }
        )

    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "CodeReview Agent",
                        "rules": list(rules_by_id.values()),
                    }
                },
                "results": sarif_results,
            }
        ],
    }
