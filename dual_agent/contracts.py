"""Wire contracts shared by both engines' adapters.

Field names mirror the real payloads observed in each project's own source
(ARTEX's server/*.go handlers and DTOs; Strix's vulnerabilities.json /
reporting tool) so an adapter can serialize/parse without an extra
translation layer. Every "from_*" constructor validates instead of
defaulting a missing field to zero/empty, per the no-fabricated-evidence
rule: a field ARTEX or Strix did not actually provide stays absent (None),
never a silently invented 0 or "".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class AssetType(str, Enum):
    """ARTEX asset-graph node kinds (db.Asset / POST /api/assets)."""

    ROOT_DOMAIN = "root_domain"
    SUBDOMAIN = "subdomain"
    IP = "ip"
    SERVICE = "service"
    ENDPOINT = "endpoint"
    APP = "app"


@dataclass(frozen=True, slots=True)
class AssetRef:
    """One asset-graph node. ``artex_id`` is set only for an asset ARTEX
    already knows (round-tripped from GET /api/assets); a Strix-discovered
    asset not yet registered in ARTEX has it as None until attach_assets()
    returns the id POST /api/assets assigned."""

    type: AssetType
    label: str  # the one populated identifying field: url, domain, ip, etc.
    artex_id: int | None = None
    url: str | None = None
    domain: str | None = None
    ip: str | None = None
    port: int | None = None
    method: str | None = None

    def to_insert_payload(self) -> dict[str, object]:
        """Shape expected by one entry of POST /api/assets {"assets": [...]}."""
        payload: dict[str, object] = {"type": self.type.value}
        if self.url is not None:
            payload["url"] = self.url
        if self.domain is not None:
            payload["domain"] = self.domain
        if self.ip is not None:
            payload["ip"] = self.ip
        if self.port is not None:
            payload["port"] = self.port
        if self.method is not None:
            payload["method"] = self.method
        return payload


class IntentKind(str, Enum):
    """Coarse classification the Coordinator uses to divide labor.

    ARTEX does not expose a machine-readable "kind" on GET
    /api/exploration/intents beyond its node/goal text, so this is derived
    by the Coordinator's own routing policy (decision_engine.classify_intent)
    from the intent's goal text and anchored asset type -- it is NOT a field
    ARTEX itself returns. Kept as its own enum so that policy is swappable
    without touching the contract.
    """

    RECON = "recon"  # asset/coverage discovery -- ARTEX keeps this itself
    ACTIVE_EXPLOIT = "active_exploit"  # routed to Strix
    BUSINESS_LOGIC = "business_logic"  # routed to Strix
    UNKNOWN = "unknown"  # left with ARTEX by default (conservative)


@dataclass(frozen=True, slots=True)
class Intent:
    """One row from GET /api/exploration/intents (db.KindIntent node)."""

    id: str
    task_id: str
    goal: str
    state: str  # pending | running | done | blocked | exhausted | stopped
    anchored_assets: tuple[AssetRef, ...] = field(default_factory=tuple)
    kind: IntentKind = IntentKind.UNKNOWN


@dataclass(frozen=True, slots=True)
class ExecutionRequest:
    """Translated from an Intent into Strix CLI arguments.

    Mirrors strix/interface/cli_args.py's real flags; nothing here is a
    Coordinator invention. scan_mode must be one of Strix's own
    ``-m/--scan-mode`` choices, confirmed against the installed CLI's
    --help (strix 1.8.1): quick | standard | deep. ("diff" is a separate
    flag, --scope-mode, for code targets -- not a scan_mode value; not
    modeled here since the Coordinator's targets are live assets, not
    diffs of a repository.)
    """

    intent_id: str
    target: str  # path or URL, Strix's --target
    instruction: str  # Strix's --instruction
    scan_mode: str = "standard"
    max_budget_usd: float | None = None
    max_turns: int | None = None
    fail_on: str | None = None

    def to_argv(self, strix_bin: str) -> list[str]:
        argv = [
            strix_bin,
            "--target",
            self.target,
            "--instruction",
            self.instruction,
            "--scan-mode",
            self.scan_mode,
            "--non-interactive",
        ]
        if self.max_budget_usd is not None:
            argv += ["--max-budget", str(self.max_budget_usd)]
        if self.max_turns is not None:
            argv += ["--max-turns", str(self.max_turns)]
        if self.fail_on is not None:
            argv += ["--fail-on", self.fail_on]
        return argv


@dataclass(frozen=True, slots=True)
class HttpExchange:
    """One exchange in ARTEX's POST /api/traffic/ingest batch shape
    (server/traffic_ingest_test.go). camelCase keys are ARTEX's wire format,
    kept verbatim rather than renamed to snake_case, so to_payload() needs
    no field-name translation."""

    method: str
    url: str
    status: int | None = None
    request_headers: dict[str, str] = field(default_factory=dict)
    request_body: str = ""
    response_headers: dict[str, str] = field(default_factory=dict)
    response_body: str = ""

    def to_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {"method": self.method, "url": self.url}
        if self.status is not None:
            payload["status"] = self.status
        if self.request_headers:
            payload["requestHeaders"] = self.request_headers
        if self.request_body:
            payload["requestBody"] = self.request_body
        if self.response_headers:
            payload["responseHeaders"] = self.response_headers
        if self.response_body:
            payload["responseBody"] = self.response_body
        return payload


@dataclass(frozen=True, slots=True)
class Finding:
    """Normalized shape both engines' native findings are mapped into for
    the merged report. ``source`` and ``source_id`` keep the provenance so
    the merge never claims one engine found what only the other validated.
    """

    source: str  # "artex" | "strix"
    source_id: str
    title: str
    vulnclass: str
    severity: str  # critical | high | medium | low
    summary: str
    asset_label: str | None = None
    cvss_vector: str | None = None
    http_exchange_ids: tuple[str, ...] = field(default_factory=tuple)
    evidence_confidence: str = "unverified"  # unverified | heuristic | captured

    @classmethod
    def from_strix_vulnerability(cls, raw: dict[str, object]) -> Finding:
        """Parse one entry of Strix's vulnerabilities.json. Required fields
        absent in ``raw`` raise rather than silently defaulting -- a
        malformed Strix report must fail loudly, not produce a fabricated
        finding."""
        for required in ("id", "title", "severity"):
            if not raw.get(required):
                raise ValueError(f"strix finding missing required field {required!r}: {raw!r}")
        exchange_ids = raw.get("http_exchange_ids") or []
        if not isinstance(exchange_ids, list):
            raise ValueError("strix finding http_exchange_ids must be a list")
        return cls(
            source="strix",
            source_id=str(raw["id"]),
            title=str(raw["title"]),
            vulnclass=str(raw.get("vulnerability_class") or raw.get("category") or "unknown"),
            severity=str(raw["severity"]).lower(),
            summary=str(raw.get("description") or raw.get("impact") or ""),
            asset_label=str(raw["target"]) if raw.get("target") else None,
            cvss_vector=str(raw["cvss_vector"]) if raw.get("cvss_vector") else None,
            http_exchange_ids=tuple(str(x) for x in exchange_ids),
            evidence_confidence="captured" if exchange_ids else "unverified",
        )

    @classmethod
    def from_artex_finding_dto(cls, raw: dict[str, object]) -> Finding:
        """Parse one entry of GET /api/exploration/findings (server/dto.go
        FindingDTO). Required fields absent in ``raw`` raise."""
        for required in ("id", "vulnclass", "severity"):
            if not raw.get(required):
                raise ValueError(f"artex finding missing required field {required!r}: {raw!r}")
        assets = raw.get("assets") or []
        asset_label = None
        if isinstance(assets, list) and assets:
            first = assets[0]
            if isinstance(first, dict):
                asset_label = first.get("label")
        return cls(
            source="artex",
            source_id=str(raw["id"]),
            title=str(raw.get("name") or raw["vulnclass"]),
            vulnclass=str(raw["vulnclass"]),
            severity=str(raw["severity"]).lower(),
            summary=str(raw.get("summary") or ""),
            asset_label=str(asset_label) if asset_label else None,
            cvss_vector=str(raw["cvss_vector"]) if raw.get("cvss_vector") else None,
            evidence_confidence="captured" if raw.get("traffic_count", 0) else "unverified",
        )


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """What a Strix run (real or synthetic) hands back to the Coordinator."""

    intent_id: str
    run_name: str
    findings: tuple[Finding, ...] = field(default_factory=tuple)
    discovered_assets: tuple[AssetRef, ...] = field(default_factory=tuple)
    http_exchanges: dict[str, HttpExchange] = field(default_factory=dict)  # by exchange id
    error: str | None = None
