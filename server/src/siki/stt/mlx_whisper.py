"""Optional Apple Silicon Metal GPU STT backend using mlx-whisper (AGENTS.md Section 4.2)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

from siki.speaker.verifier import load_audio_mono_16k
from siki.stt.base import RawSegment, STTResult, Transcriber
from siki.stt.text_sanitizer import is_hallucination_or_noise, sanitize_korean_text


class MlxWhisperTranscriber(Transcriber):
    """Apple Silicon GPU-accelerated Whisper backend via mlx-whisper (~10x faster, low CPU)."""

    def __init__(self, model_repo: str = "mlx-community/whisper-large-v3-turbo") -> None:
        self.model_repo = model_repo

    @property
    def name(self) -> str:
        short = self.model_repo.split("/")[-1]
        return f"mlx-whisper:{short}"

    def _transcribe_sync(
        self,
        audio_path: Path,
        language: str,
        custom_vocab: list[str] | None,
    ) -> STTResult:
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
        try:
            import mlx_whisper
        except ImportError as exc:
            raise RuntimeError(
                "mlx-whisper is not installed. Run `uv sync --extra stt-mlx` on Apple Silicon."
            ) from exc

        samples, sr, _ = load_audio_mono_16k(audio_path)
        audio_input: Any = samples if (sr == 16000 and samples.size > 0) else str(audio_path)
        initial_prompt = ", ".join(custom_vocab) if custom_vocab else None

        result = mlx_whisper.transcribe(
            audio_input,
            path_or_hf_repo=self.model_repo,
            language=language,
            initial_prompt=initial_prompt,
            condition_on_previous_text=False,
        )

        segments: list[RawSegment] = []
        texts: list[str] = []
        for seg in result.get("segments", []) or []:
            no_speech = float(seg.get("no_speech_prob", 0.0) or 0.0)
            comp_ratio = float(seg.get("compression_ratio", 1.0) or 1.0)
            text = sanitize_korean_text(str(seg.get("text", "")))
            if is_hallucination_or_noise(
                text,
                no_speech_prob=no_speech,
                compression_ratio=comp_ratio,
            ):
                continue
            texts.append(text)
            segments.append(
                RawSegment(
                    start_ms=max(0, int(float(seg.get("start", 0.0)) * 1000)),
                    end_ms=max(0, int(float(seg.get("end", 0.0)) * 1000)),
                    text=text,
                    speaker_id="speaker_0",
                    confidence=float(seg.get("avg_logprob", 0.0) or 0.0),
                    no_speech_prob=no_speech,
                    compression_ratio=comp_ratio,
                )
            )
        detected_lang = str(result.get("language") or language)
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
