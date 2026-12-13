"""Korean STT benchmark harness evaluated directly on the user's Week-1 calibrated ground truth.

Usage:
    cd server
    SIKI_DATA_DIR=/Users/mac/Projects/Siki/data uv run python ../benchmarks/run_benchmark.py
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from siki.config import SikiSettings
from siki.memory.speech_memory import compute_korean_cer
from siki.storage.database import SikiDatabase
from siki.stt.faster_whisper import FasterWhisperTranscriber


async def run_benchmark() -> None:
    settings = SikiSettings()
    db = SikiDatabase(settings.db_path)

    corrections = db.list_corrections(limit=200)
    # Keep the latest ground-truth correction per chunk_id
    latest_by_chunk = {}
    for cor in reversed(corrections):
        latest_by_chunk[cor.chunk_id] = cor

    if not latest_by_chunk:
        print("아직 벤치마크 정답지(교정된 전사 기록)가 없습니다.")
        print("웹 콘솔(http://localhost:8765)에서 1개 이상 전사문을 확인/교정 저장한 뒤 다시 실행하세요.")
        db.close()
        return

    memory_terms = [t.term for t in db.list_speech_memory_terms(limit=25)]
    print(f"=== Siki 한국어 STT 벤치마크 ({len(latest_by_chunk)}개 실제 녹음 정답지) ===")
    print(f"활성 음성 메모리 단어 ({len(memory_terms)}개): {', '.join(memory_terms) or '(없음)'}\n")

    stt = FasterWhisperTranscriber(
        model_size=settings.whisper_model,
        device=settings.whisper_device,
        compute_type=settings.whisper_compute_type,
    )

    modes = [
        ("baseline (메모리 없음)", None),
        ("adaptive (음성 메모리 적용)", memory_terms or None),
    ]

    for label, vocab in modes:
        cers: list[float] = []
        total_audio_sec = 0.0
        total_proc_sec = 0.0

        print(f"--- [{label}] ---")
        for chunk_id, cor in latest_by_chunk.items():
            chunk = db.get_chunk(chunk_id)
            if not chunk or not chunk.audio_path or not Path(chunk.audio_path).exists():
                print(f"  - {chunk_id}: 원본 오디오 만료/없음 (건너뜀)")
                continue

            t0 = time.perf_counter()
            res = await stt.transcribe(Path(chunk.audio_path), language="ko", custom_vocab=vocab)
            elapsed = time.perf_counter() - t0
            cer = compute_korean_cer(cor.corrected_text, res.full_text)
            cers.append(cer)
            total_audio_sec += chunk.duration_seconds
            total_proc_sec += elapsed
            print(
                f"  - {chunk_id} ({chunk.duration_seconds:.1f}s): "
                f"CER={cer * 100:.2f}%, time={elapsed:.1f}s"
            )
            print(f"    예측: {res.full_text}")

        if cers:
            avg_cer = sum(cers) / len(cers)
            rtf = total_proc_sec / max(total_audio_sec, 0.001)
            print(f"  => 평균 오타율(CER): {avg_cer * 100:.2f}% | 처리 속도(RTF): {rtf:.2f}x\n")

    db.close()


if __name__ == "__main__":
    asyncio.run(run_benchmark())
