from __future__ import annotations

import json

from dual_agent.contracts import AssetType, ExecutionRequest
from dual_agent.execution_engine import (
    StrixCLIExecutionEngine,
    extract_heuristic_http_evidence,
)


def test_extract_heuristic_http_evidence_parses_fenced_block() -> None:
    markdown = (
        "## Technical analysis\n\n"
        "```http\n"
        "POST /api/login HTTP/1.1\n"
        "Host: example.test\n\n"
        "{\"u\":\"a' OR '1'='1\"}\n"
        "```\n"
    )
    exchange = extract_heuristic_http_evidence(markdown)
    assert exchange is not None
    assert exchange.method == "POST"
    assert exchange.url == "/api/login"


def test_extract_heuristic_http_evidence_returns_none_without_a_block() -> None:
    assert extract_heuristic_http_evidence("just prose, no fenced http block") is None


def test_strix_cli_engine_parses_a_real_shaped_run_dir(tmp_path, monkeypatch) -> None:
    runs_dir = tmp_path / "strix_runs"
    runs_dir.mkdir(parents=True)
    run_dir = runs_dir / "run-001"

    def fake_run(argv, env, capture_output, text, timeout, check):  # noqa: ANN001
        # Simulated side effect of a real strix invocation: it creates its
        # own run directory and writes vulnerabilities.json while running,
        # which is why the real engine snapshots run-dir contents *before*
        # invoking the subprocess and diffs *after* -- exercised here too.
        run_dir.mkdir(parents=True)
        (run_dir / "vulnerabilities.json").write_text(
            json.dumps(
                [
                    {
                        "id": "v1",
                        "title": "SQL injection",
                        "severity": "critical",
                        "vulnerability_class": "sql_injection",
                        "target": "https://example.test/api/login",
                        "http_exchange_ids": ["101"],
                    }
                ]
            ),
            encoding="utf-8",
        )

        class _Proc:
            returncode = 2  # strix 1.8.1's real headless exit code for "findings found"
            stdout = ""
            stderr = ""

        return _Proc()

    monkeypatch.setattr("subprocess.run", fake_run)

    engine = StrixCLIExecutionEngine("strix", str(runs_dir))
    request = ExecutionRequest(
        intent_id="intent-2", target="https://example.test", instruction="go"
    )
    result = engine.run(request)

    assert result.error is None
    assert result.run_name == "run-001"
    assert len(result.findings) == 1
    assert result.findings[0].vulnclass == "sql_injection"
    assert result.findings[0].evidence_confidence == "captured"
    assert result.discovered_assets[0].type == AssetType.ENDPOINT


def test_strix_cli_engine_reports_missing_binary_as_error(tmp_path) -> None:
    engine = StrixCLIExecutionEngine("definitely-not-a-real-binary", str(tmp_path))
    request = ExecutionRequest(intent_id="i1", target="x", instruction="y")
    result = engine.run(request)
    assert result.error is not None
    assert "not found" in result.error
