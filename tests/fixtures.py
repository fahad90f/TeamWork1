"""Deterministic fixtures shared by the test suite and `python -m dual_agent
run --mode synthetic`. Every value here is invented for testing -- none of
it is a claim about a real target."""

from __future__ import annotations

from dual_agent.contracts import (
    AssetRef,
    AssetType,
    ExecutionResult,
    Finding,
    Intent,
    IntentKind,
)
from dual_agent.decision_engine import SyntheticDecisionEngine, classify_intent
from dual_agent.execution_engine import SyntheticExecutionEngine

RECON_INTENT = Intent(
    id="intent-1",
    task_id="task-1",
    goal="Enumerate subdomains and fingerprint services for example.test",
    state="pending",
    kind=classify_intent("Enumerate subdomains and fingerprint services for example.test"),
)

EXPLOIT_INTENT = Intent(
    id="intent-2",
    task_id="task-1",
    goal="Attempt SQL injection against the /api/login endpoint",
    state="pending",
    anchored_assets=(
        AssetRef(type=AssetType.ENDPOINT, label="https://example.test/api/login", artex_id=42),
    ),
    kind=classify_intent("Attempt SQL injection against the /api/login endpoint"),
)

BUSINESS_LOGIC_INTENT = Intent(
    id="intent-3",
    task_id="task-1",
    goal="Test checkout workflow for payment amount manipulation",
    state="pending",
    anchored_assets=(
        AssetRef(type=AssetType.ENDPOINT, label="https://example.test/checkout", artex_id=43),
    ),
    kind=classify_intent("Test checkout workflow for payment amount manipulation"),
)

DONE_INTENT = Intent(
    id="intent-4",
    task_id="task-1",
    goal="Attempt auth bypass on /admin",
    state="done",
    anchored_assets=(
        AssetRef(type=AssetType.ENDPOINT, label="https://example.test/admin", artex_id=44),
    ),
    kind=classify_intent("Attempt auth bypass on /admin"),
)


def make_synthetic_decision_engine() -> SyntheticDecisionEngine:
    return SyntheticDecisionEngine(
        intents=[RECON_INTENT, EXPLOIT_INTENT, BUSINESS_LOGIC_INTENT, DONE_INTENT],
        assets=[],
    )


def make_synthetic_execution_engine() -> SyntheticExecutionEngine:
    sqli_finding = Finding(
        source="strix",
        source_id="v-1",
        title="SQL injection in login form",
        vulnclass="sql_injection",
        severity="critical",
        summary="The 'username' parameter is concatenated into the login query unsanitized.",
        asset_label="https://example.test/api/login",
        http_exchange_ids=("101",),
        evidence_confidence="captured",
    )
    return SyntheticExecutionEngine(
        script={
            "intent-2": ExecutionResult(
                intent_id="intent-2",
                run_name="run-001",
                findings=(sqli_finding,),
                discovered_assets=(
                    AssetRef(
                        type=AssetType.ENDPOINT,
                        label="https://example.test/api/login",
                        url="https://example.test/api/login",
                    ),
                ),
            ),
            "intent-3": ExecutionResult(
                intent_id="intent-3",
                run_name="run-002",
                findings=(),  # no business-logic flaw found this cycle
            ),
        }
    )
