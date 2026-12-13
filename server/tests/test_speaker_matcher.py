"""Verify >=0.5s guard, threshold+margin speaker policy, and self-voice enrollment."""

from __future__ import annotations

import pytest

from siki.domain.models import VoiceProfile
from siki.speaker.matcher import select_speaker_match
from siki.speaker.verifier import AudioTooShortError, SpeakerVerifier
from tests.conftest import make_wav_bytes


def test_short_clip_under_half_second_rejected() -> None:
    verifier = SpeakerVerifier(min_seconds=0.5)
    short_wav = make_wav_bytes(duration_seconds=0.3, base_freq=180.0)
    with pytest.raises(AudioTooShortError):
        verifier.extract_from_wav(short_wav)


def test_threshold_and_margin_blocks_ambiguous_speaker() -> None:
    # Best distance is below threshold (0.30 < 0.45), but runner-up is too close (0.34 - 0.30 = 0.04 < 0.08)
    ambiguous = select_speaker_match(
        {"self": 0.30, "friend": 0.34},
        threshold=0.45,
        margin=0.08,
    )
    assert ambiguous.accepted is False
    assert ambiguous.best_id == "self"
    assert ambiguous.best_distance == pytest.approx(0.30)
    assert ambiguous.runner_up_distance == pytest.approx(0.34)

    # Clear winner with sufficient margin passes
    clear = select_speaker_match(
        {"self": 0.22, "friend": 0.41},
        threshold=0.45,
        margin=0.08,
    )
    assert clear.accepted is True
    assert clear.profile_id == "self"


def test_enroll_and_distinguish_self_vs_other_voice() -> None:
    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.35, margin=0.08)

    self_enroll_wav = make_wav_bytes(duration_seconds=2.0, base_freq=165.0)
    self_emb, dur = verifier.extract_from_wav(self_enroll_wav)
    assert dur == pytest.approx(2.0, abs=0.05)

    self_profile = VoiceProfile(
        profile_id="self",
        label="나",
        is_self=True,
        sample_duration_seconds=dur,
        embedding=self_emb.tolist(),
    )

    # Fresh clip with similar voice characteristics matches self
    self_query_emb, _ = verifier.extract_from_wav(make_wav_bytes(duration_seconds=1.2, base_freq=168.0))
    is_self, self_decision = verifier.match_embedding(self_query_emb, [self_profile])
    assert is_self is True
    assert self_decision.accepted is True

    # Distinct vocal pitch/formants (different speaker) is rejected as non-self
    other_query_emb, _ = verifier.extract_from_wav(make_wav_bytes(duration_seconds=1.2, base_freq=420.0))
    is_other_self, other_decision = verifier.match_embedding(other_query_emb, [self_profile])
    assert is_other_self is False
    assert other_decision.accepted is False


def test_multi_device_self_profiles_do_not_compete_on_margin() -> None:
    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.45, margin=0.08)
    emb_mac, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=1.5, base_freq=170.0))
    emb_phone, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=1.5, base_freq=175.0))

    profiles = [
        VoiceProfile(
            profile_id="self_mac",
            label="Mac",
            is_self=True,
            sample_duration_seconds=10.0,
            embedding=emb_mac.tolist(),
        ),
        VoiceProfile(
            profile_id="self_android_phone",
            label="Galaxy",
            is_self=True,
            sample_duration_seconds=10.0,
            embedding=emb_phone.tolist(),
        ),
    ]
    # Query close to BOTH self profiles must match self=True (not fail runner-up margin against itself!)
    query, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=1.5, base_freq=173.0))
    is_self, decision = verifier.match_embedding(query, profiles)
    assert is_self is True
    assert decision.accepted is True


def test_speaker_pre_gate_skips_non_self_and_passes_self() -> None:
    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.35, margin=0.05)
    self_wav = make_wav_bytes(duration_seconds=2.0, base_freq=170.0)
    self_emb, _ = verifier.extract_from_audio(self_wav)
    profile = VoiceProfile(
        profile_id="self",
        label="나",
        is_self=True,
        sample_duration_seconds=2.0,
        embedding=self_emb.tolist(),
    )

    assert verifier.has_potential_self_speech(self_wav, [profile], slack=0.1) is True
    other_wav = make_wav_bytes(duration_seconds=2.0, base_freq=520.0)
    assert verifier.has_potential_self_speech(other_wav, [profile], slack=0.05) is False
