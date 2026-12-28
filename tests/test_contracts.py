from __future__ import annotations

import pytest

from dual_agent.contracts import AssetRef, AssetType, ExecutionRequest, Finding, HttpExchange


def test_asset_ref_insert_payload_omits_unset_fields() -> None:
    asset = AssetRef(type=AssetType.ENDPOINT, label="x", url="https://example.test/x")
    payload = asset.to_insert_payload()
    assert payload == {"type": "endpoint", "url": "https://example.test/x"}
    assert "domain" not in payload  # never a fabricated empty string


def test_execution_request_to_argv_matches_strix_cli_flags() -> None:
    request = ExecutionRequest(
        intent_id="i1",
        target="https://example.test",
        instruction="do the thing",
        scan_mode="deep",
        max_budget_usd=5.0,
        max_turns=40,
        fail_on="high",
    )
    argv = request.to_argv("strix")
    assert argv == [
        "strix",
        "--target",
        "https://example.test",
        "--instruction",
        "do the thing",
        "--scan-mode",
        "deep",
        "--non-interactive",
        "--max-budget",
        "5.0",
        "--max-turns",
        "40",
        "--fail-on",
        "high",
    ]


def test_http_exchange_to_payload_matches_artex_ingest_shape() -> None:
    exchange = HttpExchange(
        method="POST",
        url="https://example.test/login",
        status=200,
        request_body='{"u":"a"}',
    )
    assert exchange.to_payload() == {
        "method": "POST",
        "url": "https://example.test/login",
        "status": 200,
        "requestBody": '{"u":"a"}',
    }


def test_finding_from_strix_vulnerability_requires_core_fields() -> None:
    with pytest.raises(ValueError, match="title"):
        Finding.from_strix_vulnerability({"id": "1", "severity": "high"})


def test_finding_from_strix_vulnerability_parses_minimal_entry() -> None:
    finding = Finding.from_strix_vulnerability(
        {"id": "v1", "title": "XSS", "severity": "High", "target": "https://example.test/x"}
    )
    assert finding.source == "strix"
    assert finding.severity == "high"
    assert finding.evidence_confidence == "unverified"  # no http_exchange_ids supplied


def test_finding_from_artex_finding_dto_requires_core_fields() -> None:
    with pytest.raises(ValueError, match="vulnclass"):
        Finding.from_artex_finding_dto({"id": "1", "severity": "high"})
