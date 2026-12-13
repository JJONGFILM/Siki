"""Default local Korean STT backend using faster-whisper (large-v3-turbo)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import numpy as np

from siki.speaker.verifier import load_audio_mono_16k
from siki.stt.base import RawSegment, STTResult, Transcriber
from siki.stt.text_sanitizer import is_hallucination_or_noise, sanitize_korean_text


class FasterWhisperTranscriber(Transcriber):
    """Cross-platform local Whisper backend (CPU int8 / CUDA float16)."""

    def __init__(
        self,
        model_size: str = "large-v3-turbo",
        device: str = "cpu",
        compute_type: str = "int8",
        cpu_threads: int = 2,
    ) -> None:
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.cpu_threads = max(1, cpu_threads)
        self._model: Any = None

    @property
    def name(self) -> str:
        return f"faster-whisper:{self.model_size}"

    def _get_model(self) -> Any:
        if self._model is None:
            # Avoid hf-xet download stalls on macOS/Linux by preferring standard HTTP download
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise RuntimeError(
                    "faster-whisper is not installed. Run `uv sync --extra stt-local` "
                    "or set SIKI_STT_BACKEND to a cloud plugin."
                ) from exc
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
                cpu_threads=self.cpu_threads,
            )
        return self._model

    def _transcribe_sync(
        self,
        audio_path: Path,
        language: str,
        custom_vocab: list[str] | None,
    ) -> STTResult:
        model = self._get_model()
        initial_prompt = ", ".join(custom_vocab) if custom_vocab else None

        audio_input: str | np.ndarray = str(audio_path)
        try:
            samples, sr, _ = load_audio_mono_16k(audio_path)
            if sr == 16000 and samples.size > 0:
                audio_input = samples
        except Exception:
            audio_input = str(audio_path)

        raw_segments, info = model.transcribe(
            audio_input,
            language=language,
            vad_filter=True,
            initial_prompt=initial_prompt,
        )
        segments: list[RawSegment] = []
        texts: list[str] = []
        for seg in raw_segments:
            no_speech = float(getattr(seg, "no_speech_prob", 0.0))
            comp_ratio = float(getattr(seg, "compression_ratio", 1.0))
            text = sanitize_korean_text(seg.text)
            if is_hallucination_or_noise(
                text,
                no_speech_prob=no_speech,
                compression_ratio=comp_ratio,
            ):
                continue
            texts.append(text)
            segments.append(
                RawSegment(
                    start_ms=max(0, int(seg.start * 1000)),
                    end_ms=max(0, int(seg.end * 1000)),
                    text=text,
                    speaker_id="speaker_0",
                    confidence=float(getattr(seg, "avg_logprob", 0.0)),
                    no_speech_prob=no_speech,
                    compression_ratio=comp_ratio,
                )
            )
        detected_lang = getattr(info, "language", language) or language
        return STTResult(
            engine=self.name,
            language="ko-KR" if detected_lang.startswith("ko") else detected_lang,
            full_text=" ".join(texts).strip(),
            segments=segments,
        )

    async def transcribe(
        self,
        audio_path: Path,
        *,
        language: str = "ko",
        custom_vocab: list[str] | None = None,
    ) -> STTResult:
        return await asyncio.to_thread(self._transcribe_sync, audio_path, language, custom_vocab)
