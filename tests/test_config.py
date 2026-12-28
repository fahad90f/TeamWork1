from __future__ import annotations

from dual_agent.config import EXTRA_BODY_THINKING_OFF, Settings


def test_strix_env_includes_extra_body_by_default() -> None:
    settings = Settings.from_env({"NVIDIA_API_KEY": "k"})
    env = settings.strix_env()
    assert env["LLM_EXTRA_BODY"] == EXTRA_BODY_THINKING_OFF


def test_strix_env_omits_extra_body_when_disabled() -> None:
    settings = Settings.from_env({"NVIDIA_API_KEY": "k", "DUAL_AGENT_DISABLE_THINKING": "false"})
    env = settings.strix_env()
    assert "LLM_EXTRA_BODY" not in env


def test_artex_env_uses_responses_format_when_thinking_disabled() -> None:
    settings = Settings.from_env({"NVIDIA_API_KEY": "k"})
    env = settings.artex_env()
    assert env["ARTEX_LLM_PROVIDER"] == "openai-responses"


def test_artex_env_uses_plain_openai_format_when_thinking_enabled() -> None:
    settings = Settings.from_env({"NVIDIA_API_KEY": "k", "DUAL_AGENT_DISABLE_THINKING": "false"})
    env = settings.artex_env()
    assert env["ARTEX_LLM_PROVIDER"] == "openai"
