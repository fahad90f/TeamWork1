from __future__ import annotations

from dual_agent.contracts import Finding
from dual_agent.report_merge import merge_reports


def test_merge_groups_matching_vulnclass_and_asset_as_confirmed_by_both() -> None:
    artex_finding = Finding(
        source="artex",
        source_id="a1",
        title="SQL Injection",
        vulnclass="SQL_Injection",
        severity="high",
        summary="ARTEX's own proof via bound traffic.",
        asset_label="https://example.test/api/login",
        evidence_confidence="captured",
    )
    strix_finding = Finding(
        source="strix",
        source_id="s1",
        title="SQL injection in login form",
        vulnclass="sql_injection",
        severity="critical",
        summary="Strix's own PoC.",
        asset_label="https://example.test/api/login",
        evidence_confidence="captured",
    )

    report = merge_reports([artex_finding], [strix_finding])

    assert report.total_findings == 2
    assert report.confirmed_by_both_count == 1
    (group,) = report.groups
    assert group.confirmed_by_both is True
    assert group.highest_severity == "critical"


def test_merge_keeps_unrelated_findings_in_separate_groups() -> None:
    artex_finding = Finding(
        source="artex",
        source_id="a1",
        title="Open redirect",
        vulnclass="open_redirect",
        severity="low",
        summary="",
        asset_label="https://example.test/go",
    )
    strix_finding = Finding(
        source="strix",
        source_id="s1",
        title="SSRF",
        vulnclass="ssrf",
        severity="high",
        summary="",
        asset_label="https://example.test/fetch",
    )

    report = merge_reports([artex_finding], [strix_finding])

    assert len(report.groups) == 2
    assert report.confirmed_by_both_count == 0


def test_merged_report_to_markdown_contains_both_source_tags() -> None:
    artex_finding = Finding(
        source="artex", source_id="a1", title="A", vulnclass="x", severity="low", summary=""
    )
    report = merge_reports([artex_finding], [])
    markdown = report.to_markdown()
    assert "ARTEX" in markdown
    assert "Total findings: 1" in markdown
