"""Pure-numpy speaker matching policy (threshold + runner-up margin)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

import numpy as np


@dataclass(frozen=True)
class SpeakerMatchDecision:
    """Decision record preserving near-miss distances for benchmark tuning."""

    profile_id: str | None
    best_id: str | None
    best_distance: float
    runner_up_distance: float

    @property
    def accepted(self) -> bool:
        return self.profile_id is not None

    @property
    def confidence(self) -> float:
        if not self.accepted or not isfinite(self.best_distance):
            return 0.0
        # Cosine distance is in [0, 2]; map [0, 1] cleanly to [1.0, 0.0].
        return max(0.0, min(1.0, 1.0 - self.best_distance))


def cosine_distance(a: np.ndarray, b: np.ndarray) -> float:
    """Compute cosine distance in [0, 2]; returns NaN for zero-norm vectors."""
    va = np.asarray(a, dtype=np.float32).reshape(-1)
    vb = np.asarray(b, dtype=np.float32).reshape(-1)
    if va.shape != vb.shape or va.size == 0:
        return float("nan")
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0 or not isfinite(na) or not isfinite(nb):
        return float("nan")
    sim = float(np.dot(va, vb) / (na * nb))
    sim = max(-1.0, min(1.0, sim))
    return 1.0 - sim


def select_speaker_match(
    distances: Mapping[str, float],
    *,
    threshold: float = 0.45,
    margin: float = 0.08,
) -> SpeakerMatchDecision:
    """Select enrolled profile only if best < threshold AND (runner_up - best) >= margin."""
    best_id: str | None = None
    best = float("inf")
    runner_up = float("inf")

    for candidate_id, distance in distances.items():
        if not isfinite(distance):
            continue
        if distance < best:
            best_id, runner_up, best = candidate_id, best, distance
        elif distance < runner_up:
            runner_up = distance

    has_margin = True if not isfinite(runner_up) else (runner_up - best) >= margin
    accepted = best_id is not None and best < threshold and has_margin

    return SpeakerMatchDecision(
        profile_id=best_id if accepted else None,
        best_id=best_id,
        best_distance=best,
        runner_up_distance=runner_up,
    )
