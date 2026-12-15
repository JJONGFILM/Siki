"""Adaptive Speech Memory: learns personal terms & confusion pairs from user corrections."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np

_PUNCT_STRIP = re.compile(r"^[\s.,!?;:\"'()\[\]~·…]+|[\s.,!?;:\"'()\[\]~·…]+$")
_KO_PARTICLE_SUFFIXES = (
    "에서는",
    "으로는",
    "이라는",
    "에서",
    "으로",
    "부터",
    "까지",
    "이라",
    "이야",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "에",
    "로",
    "도",
    "만",
    "과",
    "와",
    "의",
    "야",
    "라",
)


@dataclass(frozen=True)
class CorrectionPair:
    wrong: str
    right: str


def _clean_token(token: str) -> str:
    return _PUNCT_STRIP.sub("", token.strip())


def _strip_shared_korean_suffix(wrong: str, right: str) -> tuple[str, str]:
    """Strip an identical Korean particle/ending when both wrong & right share it."""
    for suffix in _KO_PARTICLE_SUFFIXES:
        if (
            len(wrong) > len(suffix) + 1
            and len(right) > len(suffix) + 1
            and wrong.endswith(suffix)
            and right.endswith(suffix)
        ):
            return wrong[: -len(suffix)], right[: -len(suffix)]
    return wrong, right


def _strip_single_korean_particle(token: str) -> str:
    for suffix in _KO_PARTICLE_SUFFIXES:
        if len(token) > len(suffix) + 1 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def _is_particle_only_edit(wrong: str, right: str) -> bool:
    """Ignore edits where only a trailing Korean particle changed (e.g. 군만두를 -> 군만두가)."""
    return _strip_single_korean_particle(wrong) == _strip_single_korean_particle(right)


def extract_correction_pairs(original_text: str, corrected_text: str) -> list[CorrectionPair]:
    """Extract learned (wrong -> right) term pairs from a user's transcript edit."""
    orig_tokens = [_clean_token(t) for t in original_text.split()]
    corr_tokens = [_clean_token(t) for t in corrected_text.split()]
    orig_tokens = [t for t in orig_tokens if t]
    corr_tokens = [t for t in corr_tokens if t]

    matcher = SequenceMatcher(None, orig_tokens, corr_tokens)
    pairs: list[CorrectionPair] = []
    seen: set[tuple[str, str]] = set()

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            continue
        orig_slice = orig_tokens[i1:i2]
        corr_slice = corr_tokens[j1:j2]

        # 1-to-1 token replacements (most common: 중국어 -> 중급반, 중국반 -> 중급반)
        if len(orig_slice) == len(corr_slice):
            for w_raw, r_raw in zip(orig_slice, corr_slice):
                w, r = _strip_shared_korean_suffix(w_raw, r_raw)
                if (
                    w
                    and r
                    and w != r
                    and len(w) >= 2
                    and len(r) >= 2
                    and not _is_particle_only_edit(w, r)
                ):
                    key = (w, r)
                    if key not in seen:
                        seen.add(key)
                        pairs.append(CorrectionPair(wrong=w, right=r))
        else:
            # Multi-token phrase replacement (e.g., "오픈 소스" -> "오픈소스")
            w_phrase = " ".join(orig_slice).strip()
            r_phrase = " ".join(corr_slice).strip()
            if (
                w_phrase
                and r_phrase
                and w_phrase != r_phrase
                and len(w_phrase) >= 2
                and len(r_phrase) <= 24
            ):
                key = (w_phrase, r_phrase)
                if key not in seen:
                    seen.add(key)
                    pairs.append(CorrectionPair(wrong=w_phrase, right=r_phrase))

    return pairs


def compute_korean_cer(reference: str, hypothesis: str) -> float:
    """Compute Character Error Rate (CER) ignoring whitespace and punctuation."""
    ref = re.sub(r"[\s.,!?;:\"'()\[\]~·…]+", "", reference)
    hyp = re.sub(r"[\s.,!?;:\"'()\[\]~·…]+", "", hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0

    # Standard dynamic programming Levenshtein distance
    n, m = len(ref), len(hyp)
    prev = list(range(m + 1))
    curr = [0] * (m + 1)
    for i in range(1, n + 1):
        curr[0] = i
        r_ch = ref[i - 1]
        for j in range(1, m + 1):
            cost = 0 if r_ch == hyp[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[m] / float(n)


def blend_voiceprint(
    existing_embedding: list[float],
    existing_seconds: float,
    new_embedding: np.ndarray,
    new_seconds: float,
    *,
    max_update_weight_seconds: float = 15.0,
) -> tuple[list[float], float]:
    """Smoothly update the enrolled self voiceprint centroid with a confirmed speech clip."""
    old_vec = np.asarray(existing_embedding, dtype=np.float32).reshape(-1)
    new_vec = np.asarray(new_embedding, dtype=np.float32).reshape(-1)
    if old_vec.shape != new_vec.shape or old_vec.size == 0:
        raise ValueError("Voiceprint embedding dimension mismatch")

    w_old = max(1.0, float(existing_seconds))
    w_new = max(0.5, min(float(new_seconds), max_update_weight_seconds))
    blended = (old_vec * w_old + new_vec * w_new) / (w_old + w_new)
    norm = float(np.linalg.norm(blended))
    if norm > 0.0:
        blended = blended / norm
    return blended.tolist(), round(existing_seconds + w_new, 3)
