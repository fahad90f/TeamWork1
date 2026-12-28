from __future__ import annotations

from dual_agent.contracts import IntentKind
from dual_agent.decision_engine import classify_intent
from tests.fixtures import make_synthetic_decision_engine


def test_classify_intent_routes_active_exploit() -> None:
    assert classify_intent("Attempt SQL injection against /login") == IntentKind.ACTIVE_EXPLOIT


def test_classify_intent_routes_business_logic() -> None:
    assert classify_intent("Test checkout for payment manipulation") == IntentKind.BUSINESS_LOGIC


def test_classify_intent_defaults_to_unknown_for_recon() -> None:
    assert classify_intent("Enumerate subdomains for example.test") == IntentKind.UNKNOWN


def test_synthetic_engine_only_lists_pending_intents() -> None:
    engine = make_synthetic_decision_engine()
    ids = {i.id for i in engine.list_pending_intents()}
    assert ids == {"intent-1", "intent-2", "intent-3"}  # intent-4 is "done"


def test_synthetic_engine_requires_pause_before_message() -> None:
    engine = make_synthetic_decision_engine()
    assert engine.send_intent_message("intent-2", "hello") is False
    assert engine.pause_intent("intent-2") is True
    assert engine.send_intent_message("intent-2", "hello") is True
    assert engine.messages == [("intent-2", "hello")]


def test_synthetic_engine_create_assets_assigns_increasing_ids() -> None:
    from dual_agent.contracts import AssetRef, AssetType

    engine = make_synthetic_decision_engine()
    ids = engine.create_assets(
        [AssetRef(type=AssetType.ENDPOINT, label="a"), AssetRef(type=AssetType.ENDPOINT, label="b")]
    )
    assert ids == [1, 2]
