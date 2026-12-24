"""STT backend registry."""

from __future__ import annotations

from siki.config import SikiSettings
from siki.stt.base import Transcriber
from siki.stt.cloud_plugins import (
    ClovaSpeechTranscriber,
    GeminiTranscriber,
    MaiTranscriber,
    MockTranscriber,
    ReturnZeroTranscriber,
)
from siki.stt.faster_whisper import FasterWhisperTranscriber
from siki.stt.mlx_whisper import MlxWhisperTranscriber


def build_transcriber(settings: SikiSettings) -> Transcriber:
    if settings.stt_backend == "faster_whisper":
        return FasterWhisperTranscriber(
            model_size=settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            cpu_threads=settings.whisper_cpu_threads,
        )
    if settings.stt_backend == "mlx_whisper":
        return MlxWhisperTranscriber(model_repo=settings.mlx_whisper_model)
    if settings.stt_backend == "gemini":
        return GeminiTranscriber(
            api_key=settings.gemini_api_key,
            model=settings.gemini_stt_model,
            fallback_model=settings.gemini_stt_fallback_model,
        )
    if settings.stt_backend == "mai":
        return MaiTranscriber(
            endpoint=settings.azure_speech_endpoint,
            api_key=settings.azure_speech_key,
            model=settings.mai_stt_model,
        )
    if settings.stt_backend == "returnzero":
        return ReturnZeroTranscriber(
            client_id=settings.returnzero_client_id,
            client_secret=settings.returnzero_client_secret,
        )
    if settings.stt_backend == "clova":
        return ClovaSpeechTranscriber(
            invoke_url=settings.clova_speech_invoke_url,
            secret_key=settings.clova_speech_secret_key,
        )
    if settings.stt_backend == "mock":
        return MockTranscriber()
    raise ValueError(f"Unsupported STT backend: {settings.stt_backend}")
