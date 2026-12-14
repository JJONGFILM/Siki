"""Live Korean spoken-utterance evaluation harness for Jev (System One) vs DefaultDecisionGate.

Usage:
    cd server
    SIKI_JEV_API_KEY=... uv run --python 3.12 python ../benchmarks/jev_curiosity_eval.py
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass

from siki.config import SikiSettings
from siki.decision.default_gate import DefaultDecisionGate
from siki.decision.jev_gate import JevDecisionGate


@dataclass(frozen=True)
class EvalCase:
    text: str
    recent: list[str]
    expected_curiosity: bool
    expected_urgent: bool
    label: str


CASES: list[EvalCase] = [
    EvalCase("메구미가 한국어로 뭐지?", ["일본 애니 보다가 나왔어"], True, False, "단어 뜻 즉답"),
    EvalCase(
        "거기 브레이크 타임 몇 시까지지?",
        ["점심에 성수동 라멘집 가자"],
        True,
        False,
        "대명사 영업시간",
    ),
    EvalCase("내일 제주도 날씨 어떻지?", ["주말에 아이랑 놀러 가려고"], True, False, "날씨 궁금증"),
    EvalCase("아 그 인터스텔라 감독 이름이 뭐더라?", ["어제 영화 얘기하다가"], True, False, "인물 기억 안남"),
    EvalCase("이게 뭐야 진짜", [], False, False, "수사적 불만"),
    EvalCase("아 오늘 날씨 왜 이래", [], False, False, "하소연"),
    EvalCase("40분에 출발?", ["준비 다 했어?"], False, False, "단순 일정 확인"),
    EvalCase("응 알았어", [], False, False, "맞장구"),
    EvalCase(
        "다음 달에 도쿄 여행이나 갈까?",
        [],
        False,
        False,
        "장기 여행 브레인스토밍(Deep Lane)",
    ),
    EvalCase("지금 바로 강남역 식당 예약해줘", ["내일 저녁 7시 2명"], False, True, "긴급 예약 실행"),
]


async def run_eval() -> None:
    api_key = os.getenv("SIKI_JEV_API_KEY", "").strip()
    settings = SikiSettings(jev_api_key=api_key)
    gate = JevDecisionGate(settings) if api_key else DefaultDecisionGate(settings)
    print(f"Evaluating backend: {gate.name} ({len(CASES)} Korean cases)\n")

    cur_ok = 0
    urg_ok = 0
    latencies: list[float] = []

    for case in CASES:
        t0 = time.perf_counter()
        dec = await gate.assess_utterance(case.text, case.recent)
        ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(ms)

        c_hit = dec.is_instant_curiosity == case.expected_curiosity
        u_hit = dec.is_urgent_action == case.expected_urgent
        cur_ok += int(c_hit)
        urg_ok += int(u_hit)
        mark = "✅" if (c_hit and u_hit) else "❌"
        print(
            f"{mark} [{case.label}] ({ms:5.0f}ms) "
            f"curiosity={dec.is_instant_curiosity}(exp={case.expected_curiosity}) "
            f"urgent={dec.is_urgent_action}(exp={case.expected_urgent}) "
            f"noise={dec.is_noise} | {dec.reason} | \"{case.text}\""
        )

    avg_ms = sum(latencies) / max(1, len(latencies))
    print(
        f"\nSummary: curiosity={cur_ok}/{len(CASES)}, urgent={urg_ok}/{len(CASES)}, "
        f"avg_latency={avg_ms:.0f}ms"
    )


if __name__ == "__main__":
    asyncio.run(run_eval())
