"""Shared pytest fixtures and synthetic 16kHz WAV generator."""

from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np
import pytest

from siki.config import SikiSettings
from siki.main import create_app
from siki.stt.cloud_plugins import MockTranscriber


def make_wav_bytes(
    *,
    duration_seconds: float = 1.5,
    base_freq: float = 180.0,
    sample_rate: int = 16000,
) -> bytes:
    """Generate a synthetic harmonic voice-like 16-bit mono PCM WAV."""
    n = int(sample_rate * duration_seconds)
    t = np.linspace(0.0, duration_seconds, n, endpoint=False, dtype=np.float32)
    signal = (
        0.5 * np.sin(2.0 * np.pi * base_freq * t)
        + 0.25 * np.sin(2.0 * np.pi * (base_freq * 2.0) * t)
        + 0.15 * np.sin(2.0 * np.pi * (base_freq * 3.2) * t)
    )
    pcm = np.clip(signal * 16000.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


@pytest.fixture()
def settings(tmp_path: Path) -> SikiSettings:
    return SikiSettings(
        data_dir=tmp_path / "siki_data",
        api_key="test-secret-key",
        stt_backend="mock",
        speaker_backend="spectral",
        analysis_mode="passthrough",
        audio_retention_days=7,
        episode_silence_seconds=0.0,
    )


@pytest.fixture()
def app(settings: SikiSettings):
    return create_app(settings, transcriber=MockTranscriber(), mount_mcp=False)
