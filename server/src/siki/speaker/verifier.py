"""Speaker voiceprint extraction and self-voice verification with >=0.5s guard."""

from __future__ import annotations

import io
import logging
import urllib.request
import wave
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from siki.domain.models import VoiceProfile
from siki.speaker.matcher import SpeakerMatchDecision, cosine_distance, select_speaker_match

logger = logging.getLogger(__name__)

CAMPPLUS_MODEL_NAME = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
CAMPPLUS_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"
)


class AudioTooShortError(ValueError):
    """Raised when an audio clip is shorter than MIN_EMBEDDING_AUDIO_DURATION."""


@dataclass(frozen=True)
class SegmentVerificationResult:
    """Windowed speaker verification outcome for a single transcript segment."""

    is_self: bool
    has_other_speaker: bool
    decision: SpeakerMatchDecision
    self_window_ratio: float


class EmbeddingExtractor(ABC):
    """Pluggable voice embedding extractor (3D-Speaker Cam++ ONNX / spectral baseline)."""

    @property
    @abstractmethod
    def dim(self) -> int:
        ...

    @abstractmethod
    def extract(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
        ...


class SherpaCampplusExtractor(EmbeddingExtractor):
    """Neural 192-dim 3D-Speaker Cam++ speaker embedding extractor via sherpa-onnx."""

    def __init__(self, model_dir: Path) -> None:
        self.model_dir = model_dir
        self.model_path = model_dir / CAMPPLUS_MODEL_NAME
        self._extractor = None

    @property
    def dim(self) -> int:
        return 192

    def _ensure_model(self) -> Path:
        if not self.model_path.exists():
            self.model_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.model_path.with_suffix(".onnx.tmp")
            logger.info("Downloading 3D-Speaker Cam++ ONNX model to %s ...", self.model_path)
            urllib.request.urlretrieve(CAMPPLUS_MODEL_URL, tmp)
            tmp.replace(self.model_path)
        return self.model_path

    def _get_extractor(self):
        if self._extractor is None:
            import sherpa_onnx

            model_path = self._ensure_model()
            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(model_path),
                num_threads=2,
                provider="cpu",
            )
            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        return self._extractor

    def extract(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
        ext = self._get_extractor()
        stream = ext.create_stream()
        stream.accept_waveform(sample_rate, np.asarray(samples, dtype=np.float32).reshape(-1).tolist())
        stream.input_finished()
        vec = np.asarray(ext.compute(stream), dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec = vec / norm
        return vec


class SpectralVoiceprintExtractor(EmbeddingExtractor):
    """Zero-dependency pure-numpy acoustic voiceprint baseline (used in lightweight tests)."""

    def __init__(self, n_fft: int = 512, hop: int = 160, n_bands: int = 32) -> None:
        self.n_fft = n_fft
        self.hop = hop
        self.n_bands = n_bands

    @property
    def dim(self) -> int:
        return self.n_bands * 2

    def extract(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size < self.n_fft:
            x = np.pad(x, (0, self.n_fft - x.size))

        # Pre-emphasis filter to highlight vocal tract formants
        x = np.append(x[0], x[1:] - 0.97 * x[:-1])

        num_frames = 1 + max(0, (x.size - self.n_fft) // self.hop)
        window = np.hanning(self.n_fft).astype(np.float32)
        frames = np.stack(
            [x[i * self.hop : i * self.hop + self.n_fft] * window for i in range(num_frames)],
            axis=0,
        )
        power = np.abs(np.fft.rfft(frames, n=self.n_fft)) ** 2
        freqs = np.fft.rfftfreq(self.n_fft, d=1.0 / sample_rate)

        # Log-spaced filterbank from 80Hz to Nyquist
        low = 80.0
        high = min(7600.0, sample_rate / 2.0)
        edges = np.geomspace(low, high, self.n_bands + 2)
        fb = np.zeros((self.n_bands, freqs.size), dtype=np.float32)
        for idx in range(self.n_bands):
            left, center, right = edges[idx], edges[idx + 1], edges[idx + 2]
            up = (freqs - left) / max(center - left, 1e-6)
            down = (right - freqs) / max(right - center, 1e-6)
            fb[idx] = np.maximum(0.0, np.minimum(up, down))

        mel = np.log1p(power @ fb.T)
        mean = mel.mean(axis=0)
        std = mel.std(axis=0)
        vec = np.concatenate([mean, std]).astype(np.float32)
        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec = vec / norm
        return vec


def _decode_via_pyav_16k(source: Path | bytes) -> tuple[np.ndarray, int, float]:
    """Decode M4A/AAC/Opus/OGG/MP3/WAV into normalized 16kHz mono float32 via PyAV."""
    import av

    container = av.open(io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else str(source))
    resampler = av.audio.resampler.AudioResampler(format="fltp", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []
    try:
        for frame in container.decode(audio=0):
            for out_frame in resampler.resample(frame):
                arr = out_frame.to_ndarray()
                chunks.append(arr.reshape(-1).astype(np.float32))
        for out_frame in resampler.resample(None):
            arr = out_frame.to_ndarray()
            chunks.append(arr.reshape(-1).astype(np.float32))
    finally:
        container.close()

    if not chunks:
        return np.zeros(0, dtype=np.float32), 16000, 0.0
    audio = np.concatenate(chunks)
    return audio, 16000, float(audio.size) / 16000.0


def load_audio_mono_16k(source: Path | bytes) -> tuple[np.ndarray, int, float]:
    """Decode WAV or compressed audio (M4A/AAC/Opus/OGG/MP3) into mono float32 samples."""
    try:
        return load_wav_mono(source)
    except (wave.Error, ValueError, EOFError):
        return _decode_via_pyav_16k(source)


def load_wav_mono(source: Path | bytes) -> tuple[np.ndarray, int, float]:
    """Decode 16-bit PCM WAV file or bytes into normalized mono float32 samples."""
    handle = io.BytesIO(source) if isinstance(source, (bytes, bytearray)) else open(source, "rb")
    try:
        with wave.open(handle, "rb") as wf:
            channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            sample_rate = wf.getframerate()
            n_frames = wf.getnframes()
            if sample_rate <= 0 or n_frames <= 0:
                return np.zeros(0, dtype=np.float32), max(sample_rate, 16000), 0.0
            raw = wf.readframes(n_frames)
    finally:
        handle.close()

    if sampwidth != 2:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth * 8}-bit (expected 16-bit PCM)")

    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    duration = float(n_frames) / float(sample_rate)
    return audio, sample_rate, duration


class SpeakerVerifier:
    """Enrolls self voiceprint and verifies speech segments against stored profiles."""

    def __init__(
        self,
        *,
        min_seconds: float = 0.5,
        threshold: float = 0.45,
        margin: float = 0.08,
        extractor: EmbeddingExtractor | None = None,
    ) -> None:
        self.min_seconds = min_seconds
        self.threshold = threshold
        self.margin = margin
        self.extractor = extractor or SpectralVoiceprintExtractor()

    def extract_from_audio(
        self,
        source: Path | bytes,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> tuple[np.ndarray, float]:
        samples, sample_rate, total_duration = load_audio_mono_16k(source)
        if start_ms is not None or end_ms is not None:
            start_idx = max(0, int(((start_ms or 0) / 1000.0) * sample_rate))
            end_idx = (
                min(samples.size, int((end_ms / 1000.0) * sample_rate))
                if end_ms is not None
                else samples.size
            )
            samples = samples[start_idx:end_idx]
            duration = samples.size / float(sample_rate)
        else:
            duration = total_duration

        if duration < self.min_seconds:
            raise AudioTooShortError(
                f"Audio duration {duration:.3f}s is below minimum {self.min_seconds:.2f}s"
            )
        embedding = self.extractor.extract(samples, sample_rate)
        return embedding, duration

    def extract_from_wav(
        self,
        source: Path | bytes,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> tuple[np.ndarray, float]:
        return self.extract_from_audio(source, start_ms=start_ms, end_ms=end_ms)

    def match_embedding(
        self,
        query_embedding: np.ndarray,
        profiles: list[VoiceProfile],
    ) -> tuple[bool, SpeakerMatchDecision]:
        # Only compare profiles with matching embedding dimensionality (safe across model upgrades)
        q_dim = int(np.asarray(query_embedding).reshape(-1).size)
        compatible = [p for p in profiles if len(p.embedding) == q_dim]
        if not compatible:
            return False, SpeakerMatchDecision(
                profile_id=None,
                best_id=None,
                best_distance=float("inf"),
                runner_up_distance=float("inf"),
            )

        # Collapse multi-device self profiles (e.g., self_mac + self_android_phone) to nearest self distance
        # so the user's own device profiles never compete against each other on the runner-up margin gate.
        # Also ignore any non-self feedback profile inside the self-voice zone (< threshold + 0.03)
        # so mixed/borderline negative feedback can never block the user's own voice.
        self_vecs = [np.asarray(p.embedding, dtype=np.float32) for p in compatible if p.is_self]
        poison_guard = self.threshold + 0.03
        distances: dict[str, float] = {}
        best_self_dist = float("inf")
        best_self_id: str | None = None
        for p in compatible:
            p_vec = np.asarray(p.embedding, dtype=np.float32)
            d = cosine_distance(query_embedding, p_vec)
            if p.is_self:
                if d < best_self_dist:
                    best_self_dist = d
                    best_self_id = p.profile_id
            else:
                if self_vecs and min(cosine_distance(p_vec, sv) for sv in self_vecs) < poison_guard:
                    continue
                distances[p.profile_id] = d

        if best_self_id is not None:
            distances[best_self_id] = best_self_dist

        decision = select_speaker_match(
            distances,
            threshold=self.threshold,
            margin=self.margin,
        )
        matched_profile = next((p for p in compatible if p.profile_id == decision.profile_id), None)
        is_self = bool(matched_profile and matched_profile.is_self)
        return is_self, decision

    def verify_segment_audio(
        self,
        source: Path | bytes,
        profiles: list[VoiceProfile],
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        window_seconds: float = 3.0,
        hop_seconds: float = 1.5,
    ) -> SegmentVerificationResult:
        """Verify speaker identity on a segment, using sliding windows for long single-block clips."""
        samples, sample_rate, total_duration = load_audio_mono_16k(source)
        if start_ms is not None or end_ms is not None:
            start_idx = max(0, int(((start_ms or 0) / 1000.0) * sample_rate))
            end_idx = (
                min(samples.size, int((end_ms / 1000.0) * sample_rate))
                if end_ms is not None
                else samples.size
            )
            samples = samples[start_idx:end_idx]
            duration = samples.size / float(sample_rate)
        else:
            duration = total_duration

        if duration < self.min_seconds:
            raise AudioTooShortError(
                f"Audio duration {duration:.3f}s is below minimum {self.min_seconds:.2f}s"
            )

        if duration <= window_seconds + hop_seconds:
            emb = self.extractor.extract(samples, sample_rate)
            is_self, decision = self.match_embedding(emb, profiles)
            return SegmentVerificationResult(
                is_self=is_self,
                has_other_speaker=not is_self,
                decision=decision,
                self_window_ratio=1.0 if is_self else 0.0,
            )

        win_samples = int(window_seconds * sample_rate)
        hop_samples = int(hop_seconds * sample_rate)
        min_win = int(self.min_seconds * sample_rate)

        windows: list[np.ndarray] = []
        pos = 0
        while pos < samples.size:
            end = min(samples.size, pos + win_samples)
            if end - pos >= min_win:
                chunk = samples[pos:end]
                if float(np.sqrt(np.mean(chunk * chunk))) >= 0.004:
                    windows.append(chunk)
            if end >= samples.size:
                break
            pos += hop_samples

        if not windows:
            emb = self.extractor.extract(samples, sample_rate)
            is_self, decision = self.match_embedding(emb, profiles)
            return SegmentVerificationResult(
                is_self=is_self,
                has_other_speaker=not is_self,
                decision=decision,
                self_window_ratio=1.0 if is_self else 0.0,
            )

        self_count = 0
        other_count = 0
        best_self_decision: SpeakerMatchDecision | None = None
        best_overall_decision: SpeakerMatchDecision | None = None

        for chunk in windows:
            emb = self.extractor.extract(chunk, sample_rate)
            win_is_self, decision = self.match_embedding(emb, profiles)
            if (
                best_overall_decision is None
                or decision.best_distance < best_overall_decision.best_distance
            ):
                best_overall_decision = decision
            if win_is_self:
                self_count += 1
                if (
                    best_self_decision is None
                    or decision.best_distance < best_self_decision.best_distance
                ):
                    best_self_decision = decision
            elif decision.profile_id is not None or decision.best_distance >= self.threshold + 0.04:
                other_count += 1

        ratio = self_count / float(len(windows))
        strong_self_hit = (
            best_self_decision is not None
            and best_self_decision.best_distance <= max(0.05, self.threshold - 0.04)
        )
        is_self = self_count > 0 and (ratio >= 0.25 or strong_self_hit)
        final_decision = (
            best_self_decision
            if (is_self and best_self_decision is not None)
            else (
                best_overall_decision
                or SpeakerMatchDecision(
                    profile_id=None,
                    best_id=None,
                    best_distance=float("inf"),
                    runner_up_distance=float("inf"),
                )
            )
        )
        return SegmentVerificationResult(
            is_self=is_self,
            has_other_speaker=(other_count > 0) or (not is_self),
            decision=final_decision,
            self_window_ratio=round(ratio, 3),
        )

    def verify_speaker_clusters(
        self,
        source: Path | bytes,
        speaker_spans: dict[str, list[tuple[int, int]]],
        profiles: list[VoiceProfile],
    ) -> dict[str, tuple[bool, SpeakerMatchDecision]]:
        """Pool audio per diarized speaker label and match each speaker cluster cleanly.

        Pooling ensures short backchannels (e.g., 0.3s '응') inherit the voiceprint of the
        speaker's full turns in the clip, and enforces at most one `self` speaker cluster.
        """
        samples, sample_rate, _ = load_audio_mono_16k(source)
        raw_results: dict[str, tuple[bool, SpeakerMatchDecision]] = {}

        for spk_id, spans in speaker_spans.items():
            slices: list[np.ndarray] = []
            for start_ms, end_ms in spans:
                s_idx = max(0, int((start_ms / 1000.0) * sample_rate))
                e_idx = min(samples.size, int((end_ms / 1000.0) * sample_rate))
                if e_idx > s_idx:
                    slices.append(samples[s_idx:e_idx])
            if not slices:
                continue
            pooled = np.concatenate(slices)
            if pooled.size / float(sample_rate) < self.min_seconds:
                continue
            emb = self.extractor.extract(pooled, sample_rate)
            is_self, decision = self.match_embedding(emb, profiles)
            raw_results[spk_id] = (is_self, decision)

        # In a multi-speaker dialogue, only the single closest accepted cluster is `self`
        self_candidates = [
            (dec.best_distance, spk_id)
            for spk_id, (is_self, dec) in raw_results.items()
            if is_self
        ]
        if len(self_candidates) > 1:
            self_candidates.sort(key=lambda item: item[0])
            winner_spk = self_candidates[0][1]
            for _, spk_id in self_candidates[1:]:
                _, dec = raw_results[spk_id]
                raw_results[spk_id] = (False, dec)
            _ = winner_spk

        return raw_results

    def has_potential_self_speech(
        self,
        source: Path | bytes,
        profiles: list[VoiceProfile],
        *,
        slack: float = 0.12,
    ) -> bool:
        """Fast pre-STT speaker gate (~30ms) to skip heavy Whisper on pure background/TV clips.

        Slides a 3.0s window (1.5s hop) with a conservative threshold (`threshold + slack`)
        so genuine multi-speaker conversations containing even brief self speech still pass through.
        """
        self_profiles = [p for p in profiles if p.is_self and len(p.embedding) == self.extractor.dim]
        if not self_profiles:
            return True

        samples, sample_rate, total_duration = load_audio_mono_16k(source)
        if total_duration < self.min_seconds or samples.size == 0:
            return False

        gate_limit = self.threshold + max(0.0, slack)
        win_samples = int(3.0 * sample_rate)
        hop_samples = int(1.5 * sample_rate)
        min_win = int(self.min_seconds * sample_rate)

        if samples.size <= int(4.0 * sample_rate):
            windows = [samples]
        else:
            windows = []
            pos = 0
            while pos < samples.size:
                end = min(samples.size, pos + win_samples)
                if end - pos >= min_win:
                    windows.append(samples[pos:end])
                if end >= samples.size:
                    break
                pos += hop_samples

        profile_vecs = [np.asarray(p.embedding, dtype=np.float32) for p in self_profiles]
        for chunk in windows:
            # Skip near-silent windows quickly
            if float(np.sqrt(np.mean(chunk * chunk))) < 0.003:
                continue
            emb = self.extractor.extract(chunk, sample_rate)
            best_dist = min(cosine_distance(emb, pv) for pv in profile_vecs)
            if best_dist <= gate_limit:
                return True
        return False
