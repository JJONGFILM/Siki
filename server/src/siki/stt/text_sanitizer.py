"""Korean transcript sanitization and Whisper hallucination/noise filtering."""

from __future__ import annotations

import re

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]+")
_MULTI_SPACE = re.compile(r"\s+")
_MEANINGFUL_CHARS = re.compile(r"[가-힣a-zA-Z0-9]")
_SINGLE_SYLLABLE_REPEAT = re.compile(r"^([가-힣])\1{1,}$")

_HALLUCINATION_PHRASES = (
    "시청해주셔서 감사합니다",
    "시청해 주셔서 감사합니다",
    "구독과 좋아요",
    "좋아요와 구독",
    "알림 설정",
    "다음 영상에서 만나요",
    "영상 끝까지 시청",
    "mbc 뉴스",
    "kbs 뉴스",
    "sbs 뉴스",
    "자막 제공",
    "한글자막",
    "번역 제공",
)


def sanitize_korean_text(text: str) -> str:
    """Remove replacement chars (U+FFFD), control chars, and normalize whitespace."""
    cleaned = _CONTROL_CHARS.sub("", text)
    cleaned = _MULTI_SPACE.sub(" ", cleaned).strip()
    return cleaned


def is_hallucination_or_noise(
    text: str,
    *,
    no_speech_prob: float = 0.0,
    compression_ratio: float = 1.0,
) -> bool:
    """Detect Whisper background-noise hallucinations, broken fragments, and empty filler."""
    cleaned = sanitize_korean_text(text)
    if not cleaned:
        return True

    if no_speech_prob > 0.65:
        return True
    if compression_ratio > 2.4:
        return True

    meaningful = "".join(_MEANINGFUL_CHARS.findall(cleaned))
    if len(meaningful) < 2:
        return True

    # Filter pure repeated single-syllable laughter/noise (e.g., "헤헤헤", "하하", "으으으")
    if _SINGLE_SYLLABLE_REPEAT.match(meaningful):
        return True

    lowered = cleaned.lower()
    if any(phrase in lowered for phrase in _HALLUCINATION_PHRASES) and len(meaningful) <= 22:
        return True

    return False
