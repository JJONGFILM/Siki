"""Pluggable Korean-specialized STT interfaces."""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class RawSegment:
    start_ms: int
    end_ms: int
    text: str
    speaker_id: str = "speaker_0"
    confidence: float = 0.0
    no_speech_prob: float = 0.0
    compression_ratio: float = 1.0


@dataclass(frozen=True)
class STTResult:
    engine: str
    language: str
    full_text: str
    segments: list[RawSegment] = field(default_factory=list)


class Transcriber(ABC):
    """Abstract interface for local and cloud Korean STT engines."""

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        ...


async def invoke_transcriber(
    transcriber: Transcriber,
    audio_path: Path,
    *,
    language: str = "ko",
    custom_vocab: list[str] | None = None,
    context_hints: list[str] | None = None,
) -> STTResult:
    """Invoke a Transcriber, passing `context_hints` when the backend supports it."""
    sig = inspect.signature(transcriber.transcribe)
    if "context_hints" in sig.parameters:
        return await transcriber.transcribe(  # type: ignore[call-arg]
            audio_path,
            language=language,
            custom_vocab=custom_vocab,
            context_hints=context_hints,
        )
    return await transcriber.transcribe(
        audio_path,
        language=language,
        custom_vocab=custom_vocab,
    )
