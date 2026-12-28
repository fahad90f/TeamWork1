"""Execution-engine adapter: Strix owns concentrated, tool-equipped
pentesting runs (browser, proxy, terminal, exploit sandbox).

* ``StrixCLIExecutionEngine`` -- the real target integration: shells out to
  the actual ``strix`` CLI (flags confirmed against
  strix/interface/cli_args.py) and parses the real output files
  (strix/report/writer.py: run.json, vulnerabilities.json). UNVERIFIED
  end-to-end: no Docker daemon / Strix sandbox image was available while
  writing this, so a real run was not exercised (see docs/SETUP.md).
* ``SyntheticExecutionEngine`` -- deterministic canned results for tests.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Protocol

from dual_agent.contracts import (
    AssetRef,
    AssetType,
    ExecutionRequest,
    ExecutionResult,
    Finding,
    HttpExchange,
)

# Best-effort, heuristic parser for a fenced HTTP block inside Strix's
# human-authored vulnerabilities/<id>.md report, used ONLY as a fallback
# when a finding carries no http_exchange_ids (i.e. Strix itself did not
# anchor it to captured proxy traffic). This is explicitly NOT the same
# evidence quality as a captured exchange: the HttpExchange it returns is
# re-parsed from prose a model wrote for humans, not read back from
# Strix's Caido-backed proxy store (which is internal to its per-run
# sandbox and not exported to disk by Strix itself as of this writing).
# Off by default (DUAL_AGENT_ENABLE_HEURISTIC_EVIDENCE=false) because
# forwarding a misparsed exchange into ARTEX's proof-closing pipeline is
# worse than forwarding nothing -- the operator opts in deliberately.
_HTTP_BLOCK_RE = re.compile(
    r"```http\s*\n(?P<method>[A-Z]+)\s+(?P<url>\S+).*?\n\n(?P<rest>.*?)```",
    re.DOTALL,
)


def extract_heuristic_http_evidence(markdown: str) -> HttpExchange | None:
    """Parse the first fenced ```http block out of a finding's markdown
    report, if any. Returns None (never a fabricated exchange) when no
    well-formed block is found."""
    match = _HTTP_BLOCK_RE.search(markdown)
    if not match:
        return None
    method = match.group("method")
    url = match.group("url")
    if not method or not url:
        return None
    return HttpExchange(method=method, url=url, response_body=match.group("rest").strip())


class ExecutionEngine(Protocol):
    def run(self, request: ExecutionRequest) -> ExecutionResult: ...


class StrixCLIExecutionEngine:
    def __init__(
        self,
        strix_bin: str,
        runs_dir: str,
        env: dict[str, str] | None = None,
        enable_heuristic_evidence: bool = False,
    ) -> None:
        self._strix_bin = strix_bin
        self._runs_dir = Path(runs_dir)
        self._env = env
        self._enable_heuristic_evidence = enable_heuristic_evidence

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        import os

        argv = request.to_argv(self._strix_bin)
        env = {**os.environ, **(self._env or {})}
        before = {p.name for p in self._runs_dir.glob("*")} if self._runs_dir.is_dir() else set()
        try:
            proc = subprocess.run(  # noqa: S603 -- operator-controlled binary path, not user input
                argv,
                env=env,
                capture_output=True,
                text=True,
                timeout=None,
                check=False,
            )
        except FileNotFoundError as exc:
            return ExecutionResult(
                intent_id=request.intent_id,
                run_name="",
                error=f"strix binary not found ({self._strix_bin!r}): {exc}",
            )
        if proc.returncode not in (0, 2):
            # Confirmed against the real installed CLI's --help (strix 1.8.1):
            # headless mode exits 2 when a finding meets --fail-on's threshold
            # (default: any finding exits 2), 0 otherwise. Anything else is a
            # real execution failure, not a scan outcome, and must not be
            # swallowed.
            return ExecutionResult(
                intent_id=request.intent_id,
                run_name="",
                error=f"strix exited {proc.returncode}: {proc.stderr[-2000:]}",
            )
        run_name = self._find_new_run(before)
        if run_name is None:
            return ExecutionResult(
                intent_id=request.intent_id,
                run_name="",
                error="strix completed but no new run directory was found "
                f"under {self._runs_dir}",
            )
        return self._parse_run(request.intent_id, run_name)

    def _find_new_run(self, before: set[str]) -> str | None:
        if not self._runs_dir.is_dir():
            return None
        after = {p.name for p in self._runs_dir.glob("*")}
        new = sorted(after - before)
        return new[-1] if new else None

    def _parse_run(self, intent_id: str, run_name: str) -> ExecutionResult:
        run_dir = self._runs_dir / run_name
        vulns_path = run_dir / "vulnerabilities.json"
        findings: list[Finding] = []
        exchanges: dict[str, HttpExchange] = {}
        if vulns_path.is_file():
            raw = json.loads(vulns_path.read_text(encoding="utf-8"))
            for entry in raw:
                try:
                    finding = Finding.from_strix_vulnerability(entry)
                except ValueError:
                    continue  # malformed entry: skipped, not fabricated
                findings.append(finding)
                if self._enable_heuristic_evidence and not finding.http_exchange_ids:
                    md_path = run_dir / "vulnerabilities" / f"{entry['id']}.md"
                    if md_path.is_file():
                        exchange = extract_heuristic_http_evidence(
                            md_path.read_text(encoding="utf-8")
                        )
                        if exchange is not None:
                            exchanges[f"heuristic:{entry['id']}"] = exchange
        discovered_assets = tuple(_assets_from_findings(findings))
        return ExecutionResult(
            intent_id=intent_id,
            run_name=run_name,
            findings=tuple(findings),
            discovered_assets=discovered_assets,
            http_exchanges=exchanges,
        )


def _assets_from_findings(findings: list[Finding]) -> list[AssetRef]:
    """Strix's own vulnerabilities.json carries ``target`` as a free-text
    label, not a typed asset -- so a derived AssetRef here is always
    AssetType.ENDPOINT with the raw string as both label and url; ARTEX
    decides on creation whether that round-trips into a real asset row.

    ``method="GET"`` is a deliberate, labeled default: confirmed live
    against a real ARTEX server that POST /api/assets rejects an endpoint
    asset with no method ("method is required"), and Strix's finding
    schema carries no HTTP method for its free-text target. GET is the
    least-surprising placeholder for display/coverage purposes; it is not
    a claim about which method the finding actually used.
    """
    out: list[AssetRef] = []
    seen: set[str] = set()
    for f in findings:
        if f.asset_label and f.asset_label not in seen:
            seen.add(f.asset_label)
            out.append(
                AssetRef(
                    type=AssetType.ENDPOINT,
                    label=f.asset_label,
                    url=f.asset_label,
                    method="GET",
                )
            )
    return out


class SyntheticExecutionEngine:
    """Deterministic test double. ``script`` maps intent_id -> a prebuilt
    ExecutionResult (or a callable producing one), so tests control exactly
    what each dispatched intent "finds" without touching Docker or a real
    strix binary."""

    def __init__(self, script: dict[str, ExecutionResult]) -> None:
        self._script = script
        self.calls: list[ExecutionRequest] = []

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        self.calls.append(request)
        if request.intent_id not in self._script:
            return ExecutionResult(
                intent_id=request.intent_id,
                run_name=f"synthetic-{request.intent_id}",
                error="no scripted result for this intent",
            )
        return self._script[request.intent_id]
