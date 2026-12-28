"""Merge ARTEX's and Strix's own, independently produced findings into one
report for the operator. This never fabricates a finding either engine did
not itself report -- it only groups and deduplicates, keeping provenance
(Finding.source/source_id) on every entry.

Dedup key is (normalized vulnclass, normalized asset_label): a heuristic,
since the two engines use different vulnerability-class vocabularies
(ARTEX's db.Asset-anchored vulnclass vs. Strix's OWASP-flavored
vulnerability_class/category). Two findings matching this key are grouped
as "likely the same issue, confirmed independently by both engines" --
exactly the signal a human reviewer should see first -- but the merge never
drops either original Finding; both stay in ``members``.
"""

from __future__ import annotations

from dataclasses import dataclass

from dual_agent.contracts import Finding


def _normalize(text: str | None) -> str:
    return (text or "").strip().lower()


def _dedup_key(finding: Finding) -> tuple[str, str]:
    return (_normalize(finding.vulnclass), _normalize(finding.asset_label))


@dataclass(frozen=True, slots=True)
class FindingGroup:
    vulnclass: str
    asset_label: str | None
    members: tuple[Finding, ...]

    @property
    def confirmed_by_both(self) -> bool:
        sources = {m.source for m in self.members}
        return {"artex", "strix"}.issubset(sources)

    @property
    def highest_severity(self) -> str:
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        return min(self.members, key=lambda m: order.get(m.severity, 99)).severity


@dataclass(frozen=True, slots=True)
class MergedReport:
    groups: tuple[FindingGroup, ...]

    @property
    def total_findings(self) -> int:
        return sum(len(g.members) for g in self.groups)

    @property
    def confirmed_by_both_count(self) -> int:
        return sum(1 for g in self.groups if g.confirmed_by_both)

    def to_markdown(self) -> str:
        order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        lines = [
            "# Combined findings report (ARTEX + Strix)",
            "",
            f"Total findings: {self.total_findings}. "
            f"Confirmed independently by both engines: {self.confirmed_by_both_count}.",
            "",
        ]
        for group in sorted(self.groups, key=lambda g: order.get(g.highest_severity, 99)):
            tag = "BOTH ENGINES" if group.confirmed_by_both else group.members[0].source.upper()
            lines.append(f"## [{group.highest_severity.upper()}] {group.vulnclass} ({tag})")
            lines.append(f"Asset: {group.asset_label or 'unlabeled'}")
            for member in group.members:
                lines.append(
                    f"- ({member.source}:{member.source_id}) {member.title} -- "
                    f"evidence: {member.evidence_confidence}"
                )
                if member.summary:
                    lines.append(f"  {member.summary}")
            lines.append("")
        return "\n".join(lines)


def merge_reports(artex_findings: list[Finding], strix_findings: list[Finding]) -> MergedReport:
    buckets: dict[tuple[str, str], list[Finding]] = {}
    for finding in [*artex_findings, *strix_findings]:
        buckets.setdefault(_dedup_key(finding), []).append(finding)
    groups = [
        FindingGroup(
            vulnclass=members[0].vulnclass,
            asset_label=members[0].asset_label,
            members=tuple(members),
        )
        for members in buckets.values()
    ]
    return MergedReport(groups=tuple(groups))
