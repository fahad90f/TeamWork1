"""Role -> model routing.

Both engines already take a model as a plain ``provider/model`` string
against an OpenAI-compatible base URL (ARTEX: ARTEX_LLM_PROVIDER=openai +
ARTEX_LLM_BASE_URL + ARTEX_LLM_MODEL; Strix: STRIX_LLM=openai/<model> +
LLM_API_BASE), confirmed against each project's own docs
(artex/docs/local-models.md, strix/docs/llm-providers/local.mdx). NVIDIA
NIM exposes the same OpenAI-compatible shape at
https://integrate.api.nvidia.com/v1, so no engine-specific NVIDIA
integration code is needed -- only correct env wiring, done here and in
.env.example.

Default model ids are current as of the 2026-12 NVIDIA API catalog
(build.nvidia.com) at the time this was written; NVIDIA renames and
retires catalog entries without notice, so FILL: reconfirm both ids there
before a real run, or override via the two DUAL_AGENT_*_MODEL variables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

NVIDIA_NIM_BASE_URL_DEFAULT = "https://integrate.api.nvidia.com/v1"
DECISION_MODEL_DEFAULT = "nvidia/llama-3.1-nemotron-ultra-253b-v1"
EXECUTION_MODEL_DEFAULT = "nvidia/llama-3.3-nemotron-super-49b-v1.5"


@dataclass(frozen=True, slots=True)
class ModelRoute:
    base_url: str
    model: str
    api_key: str | None  # None means "not configured" -- never a fake key


@dataclass(frozen=True, slots=True)
class Settings:
    artex_base_url: str
    artex_api_token: str | None
    artex_task_id: str | None
    strix_bin: str
    strix_runs_dir: str
    artex_vendor_dir: str
    strix_vendor_dir: str
    decision_route: ModelRoute
    execution_route: ModelRoute
    max_concurrency: int
    max_cycles: int
    enable_heuristic_evidence: bool

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        e = env if env is not None else os.environ
        nim_base = e.get("NVIDIA_API_BASE", NVIDIA_NIM_BASE_URL_DEFAULT)
        nim_key = e.get("NVIDIA_API_KEY") or None
        return cls(
            artex_base_url=e.get("ARTEX_BASE_URL", "http://localhost:8787"),
            artex_api_token=e.get("ARTEX_API_TOKEN") or None,
            artex_task_id=e.get("ARTEX_TASK_ID") or None,
            strix_bin=e.get("STRIX_BIN", "strix"),
            strix_runs_dir=e.get("STRIX_RUNS_DIR", "./strix_runs"),
            artex_vendor_dir=e.get("ARTEX_VENDOR_DIR", "./vendor/artex"),
            strix_vendor_dir=e.get("STRIX_VENDOR_DIR", "./vendor/strix"),
            decision_route=ModelRoute(
                base_url=nim_base,
                model=e.get("DUAL_AGENT_DECISION_MODEL", DECISION_MODEL_DEFAULT),
                api_key=nim_key,
            ),
            execution_route=ModelRoute(
                base_url=nim_base,
                model=e.get("DUAL_AGENT_EXECUTION_MODEL", EXECUTION_MODEL_DEFAULT),
                api_key=nim_key,
            ),
            max_concurrency=int(e.get("DUAL_AGENT_MAX_CONCURRENCY", "2")),
            max_cycles=int(e.get("DUAL_AGENT_MAX_CYCLES", "5")),
            enable_heuristic_evidence=e.get(
                "DUAL_AGENT_ENABLE_HEURISTIC_EVIDENCE", "false"
            ).lower()
            in ("1", "true", "yes"),
        )

    def artex_env(self) -> dict[str, str]:
        """Env vars to set on the ARTEX server process/container so its own
        LLM profile points at the decision route (ARTEX's own documented
        generic-OpenAI-endpoint config, not a new mechanism)."""
        out = {
            "ARTEX_LLM_PROVIDER": "openai",
            "ARTEX_LLM_BASE_URL": self.decision_route.base_url,
            "ARTEX_LLM_MODEL": self.decision_route.model,
        }
        if self.decision_route.api_key:
            out["ARTEX_LLM_API_KEY"] = self.decision_route.api_key
        return out

    def strix_env(self) -> dict[str, str]:
        """Env vars to set before invoking the strix CLI so it points at the
        execution route (Strix's own documented openai/<model> + LLM_API_BASE
        path for any OpenAI-compatible server)."""
        out = {
            "STRIX_LLM": f"openai/{self.execution_route.model}",
            "LLM_API_BASE": self.execution_route.base_url,
        }
        if self.execution_route.api_key:
            out["LLM_API_KEY"] = self.execution_route.api_key
        return out
