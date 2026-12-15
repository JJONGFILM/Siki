"""Side-by-side Korean STT & Speakly Polish comparison tool.

Usage:
    cd server
    SIKI_GEMINI_API_KEY=... uv run --python 3.12 python ../benchmarks/stt_compare_eval.py path/to/clip.m4a
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

from siki.config import SikiSettings
from siki.domain.models import TranscriptSegment
from siki.stt.cloud_plugins import GeminiTranscriber
from siki.stt.polisher import TranscriptPolisher

MODELS = [
    "gemini-transcribe-1",
    "gemini-3.5-transcribe",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
]


async def compare(audio_path: Path) -> None:
    api_key = os.getenv("SIKI_GEMINI_API_KEY", "").strip()
    if not api_key:
        print("Error: set SIKI_GEMINI_API_KEY in environment.", file=sys.stderr)
        sys.exit(2)

    settings = SikiSettings(
        gemini_api_key=api_key,
        stt_polish_enabled=True,
        stt_polish_backend="gemini",
        stt_polish_model="gemini-3.5-flash",
    )
    polisher = TranscriptPolisher(settings)

    print(f"Comparing {len(MODELS)} Gemini STT models on: {audio_path}\n")
    for model in MODELS:
        stt = GeminiTranscriber(api_key=api_key, model=model, fallback_model="")
        t0 = time.perf_counter()
        try:
            res = await stt.transcribe(audio_path, language="ko")
            stt_ms = (time.perf_counter() - t0) * 1000.0
            segs = [
                TranscriptSegment(
                    speaker_id=s.speaker_id,
                    start_ms=s.start_ms,
                    end_ms=s.end_ms,
                    text=s.text,
                )
                for s in res.segments
            ]
            t1 = time.perf_counter()
            pol = await polisher.polish_utterance(segs)
            pol_ms = (time.perf_counter() - t1) * 1000.0
            print(f"=== {model} (STT {stt_ms:.0f}ms + Polish {pol_ms:.0f}ms) ===")
            print(f"  RAW   : {res.full_text}")
            print(f"  POLISH: {pol.polished_text}\n")
        except Exception as exc:
            print(f"=== {model} FAILED: {exc} ===\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python benchmarks/stt_compare_eval.py <audio_file>", file=sys.stderr)
        sys.exit(2)
    asyncio.run(compare(Path(sys.argv[1])))
