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


def test_windowed_verification_detects_mixed_speakers_in_long_clip() -> None:
    import io
    import wave

    import numpy as np

    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.35, margin=0.06)
    self_wav = make_wav_bytes(duration_seconds=2.0, base_freq=170.0)
    self_emb, _ = verifier.extract_from_audio(self_wav)
    profile = VoiceProfile(
        profile_id="self",
        label="나",
        is_self=True,
        sample_duration_seconds=2.0,
        embedding=self_emb.tolist(),
    )

    # Concatenate 3.5s of self voice (170Hz) + 3.5s of distinct other voice (520Hz) -> 7.0s single clip
    sr = 16000
    t = np.linspace(0.0, 3.5, int(sr * 3.5), endpoint=False)
    part_self = 0.25 * np.sin(2.0 * np.pi * 170.0 * t) + 0.12 * np.sin(2.0 * np.pi * 340.0 * t)
    part_other = 0.25 * np.sin(2.0 * np.pi * 520.0 * t) + 0.12 * np.sin(2.0 * np.pi * 1040.0 * t)
    mixed = np.concatenate([part_self, part_other])
    pcm = (np.clip(mixed, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    res = verifier.verify_segment_audio(buf.getvalue(), [profile])
    assert res.is_self is True
    assert res.has_other_speaker is True
    assert 0.25 <= res.self_window_ratio < 1.0


def test_gemini_diarized_turn_parser_and_speaker_cluster_matching() -> None:
    import io
    import json
    import wave

    import numpy as np

    from siki.stt.cloud_plugins import GeminiTranscriber

    raw_json = json.dumps(
        [
            {"speaker": "speaker_1", "start_ms": 0, "end_ms": 1200, "text": "안 되는 거 아닐까?"},
            {"speaker": "speaker_1", "start_ms": 1600, "end_ms": 2800, "text": "너무 끈적하더라."},
            {"speaker": "speaker_2", "start_ms": 3000, "end_ms": 4800, "text": "그거 말고 다른 걸로 하자."},
            {"speaker": "speaker_1", "start_ms": 4900, "end_ms": 5200, "text": "응."},
        ],
        ensure_ascii=False,
    )
    turns = GeminiTranscriber._parse_diarized_turns(raw_json, duration_ms=5500)
    # Adjacent speaker_1 turns within 1.5s merge cleanly; speaker switch stays separate
    assert len(turns) == 3
    assert turns[0].speaker_id == "speaker_1"
    assert "안 되는 거 아닐까?" in turns[0].text and "너무 끈적하더라." in turns[0].text
    assert turns[1].speaker_id == "speaker_2"
    assert turns[2].speaker_id == "speaker_1" and turns[2].text == "응."

    # Build 5.5s audio: 0..2.9s self (170Hz), 2.9..4.9s other (520Hz), 4.9..5.5s self (170Hz)
    sr = 16000
    t1 = np.linspace(0.0, 2.9, int(sr * 2.9), endpoint=False)
    t2 = np.linspace(0.0, 2.0, int(sr * 2.0), endpoint=False)
    t3 = np.linspace(0.0, 0.6, int(sr * 0.6), endpoint=False)
    wave_all = np.concatenate(
        [
            0.25 * np.sin(2.0 * np.pi * 170.0 * t1) + 0.12 * np.sin(2.0 * np.pi * 340.0 * t1),
            0.25 * np.sin(2.0 * np.pi * 520.0 * t2) + 0.12 * np.sin(2.0 * np.pi * 1040.0 * t2),
            0.25 * np.sin(2.0 * np.pi * 170.0 * t3) + 0.12 * np.sin(2.0 * np.pi * 340.0 * t3),
        ]
    )
    pcm = (np.clip(wave_all, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.35, margin=0.06)
    self_emb, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=2.0, base_freq=170.0))
    profile = VoiceProfile(
        profile_id="self",
        label="나",
        is_self=True,
        sample_duration_seconds=2.0,
        embedding=self_emb.tolist(),
    )

    spans = {"speaker_1": [(0, 2800), (4900, 5200)], "speaker_2": [(3000, 4800)]}
    clusters = verifier.verify_speaker_clusters(buf.getvalue(), spans, [profile])
    assert clusters["speaker_1"][0] is True
    assert clusters["speaker_2"][0] is False


def test_poisoned_negative_profile_close_to_self_does_not_block_self_voice() -> None:
    verifier = SpeakerVerifier(min_seconds=0.5, threshold=0.45, margin=0.08)
    self_emb, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=1.5, base_freq=170.0))
    poisoned_neg_emb, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=1.5, base_freq=172.0))
    profiles = [
        VoiceProfile(
            profile_id="self_android_phone",
            label="나",
            is_self=True,
            sample_duration_seconds=30.0,
            embedding=self_emb.tolist(),
        ),
        VoiceProfile(
            profile_id="other_mixed_clip",
            label="주변 사람 (피드백)",
            is_self=False,
            sample_duration_seconds=16.0,
            embedding=poisoned_neg_emb.tolist(),
        ),
    ]
    query, _ = verifier.extract_from_audio(make_wav_bytes(duration_seconds=1.5, base_freq=171.0))
    is_self, dec = verifier.match_embedding(query, profiles)
    assert is_self is True
    assert dec.accepted is True
