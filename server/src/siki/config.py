"""Siki server configuration."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class SikiSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SIKI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "0.0.0.0"
    port: int = 8765
    data_dir: Path = Path("./data")
    api_key: str = "change-me-local-dev-key"

    # Privacy & retention defaults (AGENTS.md Section 2)
    audio_retention_days: int = Field(default=7, ge=0, le=365)
    retention_sweep_interval_seconds: int = Field(default=3600, ge=30)

    # Korean STT backend
    stt_backend: Literal[
        "faster_whisper", "mlx_whisper", "gemini", "mai", "returnzero", "clova", "mock"
    ] = "faster_whisper"
    whisper_model: str = "large-v3-turbo"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = Field(default=2, ge=1, le=16)
    mlx_whisper_model: str = "mlx-community/whisper-large-v3-turbo"
    stt_language: str = "ko"

    # Optional cloud Korean STT credentials
    gemini_api_key: str = ""
    gemini_stt_model: str = "gemini-transcribe-1"
    gemini_stt_fallback_model: str = ""
    azure_speech_endpoint: str = ""
    azure_speech_key: str = ""
    mai_stt_model: str = "MAI-Transcribe-2.5"
    returnzero_client_id: str = ""
    returnzero_client_secret: str = ""
    clova_speech_invoke_url: str = ""
    clova_speech_secret_key: str = ""

    # Speakly-style context-aware transcript polishing (utterance & episode level)
    anthropic_api_key: str = ""
    stt_polish_enabled: bool = True
    stt_polish_backend: Literal["auto", "anthropic", "gemini", "openai_compat", "off"] = "auto"
    stt_polish_model: str = "claude-haiku-5-5"
    stt_episode_polish_model: str = "claude-sonnet-5-6"
    stt_polish_timeout_seconds: float = Field(default=12.0, ge=1.0, le=60.0)
    stt_episode_polish_timeout_seconds: float = Field(default=40.0, ge=1.0, le=120.0)

    # Speaker verification policy (empirically calibrated with 3D-Speaker Cam++ ONNX)
    speaker_backend: Literal["sherpa_campplus", "spectral"] = "sherpa_campplus"
    speaker_min_seconds: float = Field(default=0.5, gt=0.0)
    speaker_match_threshold: float = Field(default=0.45, gt=0.0, lt=2.0)
    speaker_match_margin: float = Field(default=0.08, ge=0.0, lt=2.0)
    speaker_pre_gate: bool = True
    speaker_pre_gate_slack: float = Field(default=0.12, ge=0.0, le=0.5)

    # Analysis mode (AGENTS.md Section 4.4)
    analysis_mode: Literal["passthrough", "local_llm", "byok_api", "cli_plugin"] = "passthrough"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:7b"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    cli_command: str = "claude"
    cli_model: str = "haiku"
    proactive_auto_run: bool = True

    # User locale for research/shopping handoffs (empty user_country disables locale guidance)
    user_country: str = "대한민국"
    user_currency: str = "원(KRW)"
    shopping_sites: str = "쿠팡, 네이버 쇼핑, 11번가"

    # Optional secret token protecting Remote HTTPS MCP (e.g., Claude Duet via Cloudflare Tunnel)
    mcp_token: str = ""

    # Optional real-time push webhook (e.g., Claude Routine API Trigger or Grok Bot webhook)
    handoff_webhook_url: str = ""
    handoff_webhook_token: str = ""

    # Optional macOS direct bridge to push real-time handoffs into Claude Duet (#siki)
    duet_bridge_enabled: bool = False
    duet_bridge_channel: str = "siki"
    duet_bridge_channel_routes: str = ""
    duet_bridge_binary: str = ""
    duet_bridge_allow_switch: bool = True

    # Episode Assembler & Memory Palace (topic-organized long-term memory)
    memory_palace_enabled: bool = True
    episode_silence_seconds: float = Field(default=75.0, ge=0.0, le=3600.0)
    episode_continuity_window_minutes: int = Field(default=60, ge=1, le=1440)
    episode_max_duration_seconds: float = Field(default=900.0, ge=30.0, le=7200.0)
    episode_flush_poll_seconds: float = Field(default=5.0, ge=0.1, le=60.0)

    # DecisionGate & Jev (TypeSafe AI System One) + Real-Time Fast Lane
    decision_backend: Literal["auto", "default", "jev"] = "auto"
    jev_api_key: str = ""
    jev_base_url: str = "https://api.typesafe.ai"
    jev_model: str = "jev-latest"
    jev_timeout_seconds: float = Field(default=6.0, ge=0.5, le=30.0)
    jev_curiosity_threshold: float = Field(default=0.65, ge=0.1, le=0.99)
    jev_urgent_threshold: float = Field(default=0.65, ge=0.1, le=0.99)
    jev_noise_threshold: float = Field(default=0.75, ge=0.1, le=0.99)
    fast_lane_enabled: bool = True
    fast_lane_cooldown_seconds: float = Field(default=15.0, ge=0.0, le=300.0)
    fast_lane_context_utterances: int = Field(default=4, ge=0, le=10)
    # Backlog uploaded after an outage is no longer "real time"; leave it to the Deep Lane
    fast_lane_max_age_seconds: float = Field(default=900.0, ge=0.0)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "siki.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    @property
    def voiceprint_dir(self) -> Path:
        return self.data_dir / "voiceprints"

    @property
    def releases_dir(self) -> Path:
        return self.data_dir / "releases"
