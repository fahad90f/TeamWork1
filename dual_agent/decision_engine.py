"""Decision-engine adapter: ARTEX owns planning, coverage, and the asset
graph. Two implementations share one Protocol:

* ``ArtexHTTPDecisionEngine`` -- the real target integration, against
  ARTEX's actual REST routes (observed directly in
  artex/server/server.go's route table; this file names each route it
  calls next to the call). UNVERIFIED end-to-end: no live ARTEX instance
  was reachable while writing this, so exercise it against a real server
  before trusting it (see docs/SETUP.md's verification commands).
* ``SyntheticDecisionEngine`` -- an in-memory fixture for deterministic
  tests of the Coordinator's routing/feedback logic, independent of any
  live ARTEX server.
"""

from __future__ import annotations

from typing import Protocol

from dual_agent.contracts import AssetRef, Intent, IntentKind

# Intent-text keywords the Coordinator's own routing policy (not an ARTEX
# field) uses to decide what gets handed to Strix's execution toolkit versus
# left with ARTEX's own planner/worker loop. Conservative by design: an
# unmatched intent stays with ARTEX (IntentKind.UNKNOWN), since ARTEX already
# runs it natively -- misrouting a recon intent to Strix would waste a run,
# while under-routing just means ARTEX keeps doing what it already does.
_ACTIVE_EXPLOIT_HINTS = (
    "exploit",
    "poc",
    "proof of concept",
    "bypass",
    "injection",
    "xss",
    "ssrf",
    "rce",
    "deserializ",
    "idor",
    "privilege escalation",
    "auth bypass",
)
_BUSINESS_LOGIC_HINTS = (
    "business logic",
    "race condition",
    "workflow",
    "payment",
    "checkout",
)


def classify_intent(goal_text: str) -> IntentKind:
    """Coordinator-side routing policy. Pure function, independent of any
    adapter, so its division-of-labor logic is unit-testable on its own."""
    lowered = goal_text.lower()
    if any(hint in lowered for hint in _BUSINESS_LOGIC_HINTS):
        return IntentKind.BUSINESS_LOGIC
    if any(hint in lowered for hint in _ACTIVE_EXPLOIT_HINTS):
        return IntentKind.ACTIVE_EXPLOIT
    return IntentKind.UNKNOWN


DEFAULT_ASSET_SOURCE_SUMMARY = "dual_agent: asset discovered by the Strix execution engine"


class DecisionEngine(Protocol):
    def list_pending_intents(self, limit: int = 50) -> list[Intent]: ...

    def list_assets(self) -> list[AssetRef]: ...

    def coverage_frontier(self) -> dict[str, object]: ...

    def pause_intent(self, intent_id: str) -> bool: ...

    def send_intent_message(self, intent_id: str, message: str) -> bool: ...

    def attach_assets(
        self, asset_ids: list[int], source_summary: str = DEFAULT_ASSET_SOURCE_SUMMARY
    ) -> bool: ...

    def create_assets(self, assets: list[AssetRef]) -> list[int]: ...

    def deepen_finding(self, finding_id: str, note: str) -> bool: ...


class ArtexHTTPDecisionEngine:
    """Real adapter. httpx is imported lazily so importing this module (and
    testing against SyntheticDecisionEngine) never requires the dependency
    to be installed."""

    def __init__(self, base_url: str, task_id: str, api_token: str | None) -> None:
        self._base_url = base_url.rstrip("/")
        self._task_id = task_id
        self._token = api_token

    def _client(self):
        import httpx

        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return httpx.Client(base_url=self._base_url, headers=headers, timeout=30.0)

    def list_pending_intents(self, limit: int = 50) -> list[Intent]:
        # GET /api/exploration/intents?task=<id>&limit=<n>
        with self._client() as c:
            resp = c.get(
                "/api/exploration/intents",
                params={"task": self._task_id, "limit": limit},
            )
            resp.raise_for_status()
            data = resp.json()
        rows = data if isinstance(data, list) else data.get("items", [])
        intents: list[Intent] = []
        for row in rows:
            if row.get("state") not in ("pending", None, ""):
                continue
            goal = str(row.get("goal") or row.get("text") or "")
            intents.append(
                Intent(
                    id=str(row["id"]),
                    task_id=self._task_id,
                    goal=goal,
                    state=str(row.get("state") or "pending"),
                    kind=classify_intent(goal),
                )
            )
        return intents

    def list_assets(self) -> list[AssetRef]:
        # GET /api/assets?task_id=<id>
        # Confirmed live: the real response is {"assets": [...], "count",
        # "total"}, not a bare list or {"items": [...]} as first assumed.
        with self._client() as c:
            resp = c.get("/api/assets", params={"task_id": self._task_id})
            resp.raise_for_status()
            rows = resp.json()
        out: list[AssetRef] = []
        for row in rows if isinstance(rows, list) else rows.get("assets", []):
            out.append(
                AssetRef(
                    type=row.get("type", "endpoint"),  # type: ignore[arg-type]
                    label=row.get("label") or row.get("url") or row.get("domain") or "",
                    artex_id=row.get("id"),
                    url=row.get("url"),
                    domain=row.get("domain"),
                    ip=row.get("ip"),
                )
            )
        return out

    def coverage_frontier(self) -> dict[str, object]:
        # GET /api/tasks/{id}/coverage/frontier
        with self._client() as c:
            resp = c.get(f"/api/tasks/{self._task_id}/coverage/frontier")
            resp.raise_for_status()
            return resp.json()

    def pause_intent(self, intent_id: str) -> bool:
        # POST /api/tasks/{id}/intents/{iid}/control  {"action":"pause"}
        with self._client() as c:
            resp = c.post(
                f"/api/tasks/{self._task_id}/intents/{intent_id}/control",
                json={"action": "pause"},
            )
            return resp.status_code == 200

    def send_intent_message(self, intent_id: str, message: str) -> bool:
        # POST /api/tasks/{id}/intents/{iid}/messages  {"message": "...", "request_id": "..."}
        # Only valid once the intent is paused (server/intent_intervention.go);
        # callers must pause_intent() first, which the Coordinator does.
        import uuid

        with self._client() as c:
            resp = c.post(
                f"/api/tasks/{self._task_id}/intents/{intent_id}/messages",
                json={"message": message[:4000], "request_id": f"dual-agent-{uuid.uuid4().hex[:24]}"},
            )
            return resp.status_code == 200

    def create_assets(self, assets: list[AssetRef]) -> list[int]:
        # POST /api/assets  {"task_id": <id>, "assets": [...]}
        # Confirmed live against a real server: on any per-entry failure
        # "results" is JSON null, not []; errors must be surfaced, not
        # swallowed into a silently-partial id list.
        if not assets:
            return []
        with self._client() as c:
            resp = c.post(
                "/api/assets",
                json={
                    "task_id": int(self._task_id),
                    "assets": [a.to_insert_payload() for a in assets],
                },
            )
            resp.raise_for_status()
            data = resp.json()
        errors = data.get("errors") or []
        if errors:
            raise RuntimeError(f"POST /api/assets rejected {len(errors)} of {len(assets)}: {errors}")
        results = data.get("results") or (data if isinstance(data, list) else [])
        return [int(r["id"]) for r in results if "id" in r]

    def attach_assets(self, asset_ids: list[int], source_summary: str = DEFAULT_ASSET_SOURCE_SUMMARY) -> bool:
        # POST /api/tasks/{id}/assets  {"asset_ids": [...], "source_summary": "..."}
        # source_summary is required server-side -- confirmed live: omitting
        # it gets 400 "invalid task asset association: source_summary is required".
        if not asset_ids:
            return True
        with self._client() as c:
            resp = c.post(
                f"/api/tasks/{self._task_id}/assets",
                json={"asset_ids": asset_ids, "source_summary": source_summary},
            )
            return resp.status_code == 200

    def deepen_finding(self, finding_id: str, note: str) -> bool:
        # POST /api/exploration/findings/{id}/deepen
        with self._client() as c:
            resp = c.post(
                f"/api/exploration/findings/{finding_id}/deepen",
                json={"note": note[:4000]},
            )
            return resp.status_code == 200


class SyntheticDecisionEngine:
    """Deterministic in-memory fixture. No network, no Docker, no database --
    used by tests/test_coordinator.py to verify the Coordinator's division
    and feedback logic in isolation from either live engine."""

    def __init__(self, intents: list[Intent], assets: list[AssetRef] | None = None) -> None:
        self._intents = {i.id: i for i in intents}
        self._assets = {a.artex_id: a for a in (assets or []) if a.artex_id is not None}
        self._next_asset_id = max(self._assets, default=0) + 1
        self.paused: list[str] = []
        self.messages: list[tuple[str, str]] = []
        self.attached: list[int] = []
        self.deepened: list[tuple[str, str]] = []

    def list_pending_intents(self, limit: int = 50) -> list[Intent]:
        return [i for i in self._intents.values() if i.state == "pending"][:limit]

    def list_assets(self) -> list[AssetRef]:
        return list(self._assets.values())

    def coverage_frontier(self) -> dict[str, object]:
        pending = [i.id for i in self._intents.values() if i.state == "pending"]
        return {"uncovered_intent_ids": pending}

    def pause_intent(self, intent_id: str) -> bool:
        if intent_id not in self._intents:
            return False
        self.paused.append(intent_id)
        return True

    def send_intent_message(self, intent_id: str, message: str) -> bool:
        if intent_id not in self.paused:
            return False  # mirrors the real server: must be paused first
        self.messages.append((intent_id, message))
        return True

    def create_assets(self, assets: list[AssetRef]) -> list[int]:
        ids = []
        for a in assets:
            new_id = self._next_asset_id
            self._next_asset_id += 1
            self._assets[new_id] = a
            ids.append(new_id)
        return ids

    def attach_assets(self, asset_ids: list[int], source_summary: str = DEFAULT_ASSET_SOURCE_SUMMARY) -> bool:
        self.attached.extend(asset_ids)
        return True

    def deepen_finding(self, finding_id: str, note: str) -> bool:
        self.deepened.append((finding_id, note))
        return True
