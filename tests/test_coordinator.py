from __future__ import annotations

from dual_agent.coordinator import Coordinator
from dual_agent.decision_engine import SyntheticDecisionEngine
from tests.fixtures import make_synthetic_decision_engine, make_synthetic_execution_engine


def test_coordinator_routes_only_exploit_and_business_logic_intents() -> None:
    decision = make_synthetic_decision_engine()
    execution = make_synthetic_execution_engine()
    coordinator = Coordinator(decision, execution, max_concurrency=2)

    log = coordinator.run_cycle(0)

    # intent-1 (recon) is never dispatched: it stays with ARTEX's own loop.
    assert set(log.dispatched) == {"intent-2", "intent-3"}
    assert {c.intent_id for c in execution.calls} == {"intent-2", "intent-3"}


def test_coordinator_feeds_strix_findings_back_through_pause_and_message() -> None:
    decision = make_synthetic_decision_engine()
    execution = make_synthetic_execution_engine()
    coordinator = Coordinator(decision, execution, max_concurrency=2)

    coordinator.run_cycle(0)

    assert "intent-2" in decision.paused  # SQLi finding came back on intent-2
    assert len(decision.messages) == 1
    message_intent_id, message_text = decision.messages[0]
    assert message_intent_id == "intent-2"
    assert "sql_injection" in message_text
    assert "critical" in message_text
    # intent-3 found nothing this cycle: no message, no pause for it.
    assert "intent-3" not in decision.paused


def test_coordinator_registers_discovered_assets_back_into_artex() -> None:
    decision = make_synthetic_decision_engine()
    execution = make_synthetic_execution_engine()
    coordinator = Coordinator(decision, execution, max_concurrency=2)

    log = coordinator.run_cycle(0)

    assert decision.attached == [1]  # the single discovered asset got id 1
    assert log.assets_created == 1


def test_coordinator_run_stops_as_soon_as_a_cycle_dispatches_nothing() -> None:
    decision = SyntheticDecisionEngine(intents=[])  # nothing pending, nothing routable
    execution = make_synthetic_execution_engine()
    coordinator = Coordinator(decision, execution, max_concurrency=2)

    logs = coordinator.run(max_cycles=5)

    assert len(logs) == 1  # stopped after the first empty cycle, not all 5
    assert logs[0].dispatched == []


def test_coordinator_run_never_exceeds_max_cycles() -> None:
    decision = make_synthetic_decision_engine()  # keeps dispatching every cycle
    execution = make_synthetic_execution_engine()
    coordinator = Coordinator(decision, execution, max_concurrency=2)

    logs = coordinator.run(max_cycles=3)

    assert len(logs) == 3
    assert all(len(log.dispatched) == 2 for log in logs)
