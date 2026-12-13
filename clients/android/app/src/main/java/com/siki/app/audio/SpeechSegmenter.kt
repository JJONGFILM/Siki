package com.siki.app.audio

import kotlin.math.sqrt

/**
 * Pluggable on-device VAD detector.
 * Default implementation uses lightweight adaptive RMS energy so the app compiles
 * and runs immediately; swap with Sherpa-ONNX Silero VAD (`silero_vad.onnx`) by implementing
 * this interface over `com.k2fsa.sherpa.onnx.Vad.acceptWaveform`.
 */
interface VadDetector {
    fun isSpeech(frame: ShortArray): Boolean
    fun lastRms(): Float = 0f
    fun updateThreshold(threshold: Float) {}
    fun reset() {}
}

class EnergyVadDetector(
    @Volatile var rmsThreshold: Float = 0.025f,
) : VadDetector {
    @Volatile
    private var recentRms: Float = 0f

    override fun isSpeech(frame: ShortArray): Boolean {
        if (frame.isEmpty()) return false
        var sumSq = 0.0
        for (sample in frame) {
            val norm = sample / 32768.0
            sumSq += norm * norm
        }
        val rms = sqrt(sumSq / frame.size).toFloat()
        recentRms = rms
        return rms >= rmsThreshold
    }

    override fun lastRms(): Float = recentRms

    override fun updateThreshold(threshold: Float) {
        // Map AI speech probability threshold (0.15..0.90) reasonably if Energy fallback is active
        rmsThreshold = if (threshold > 0.12f) (threshold * 0.06f).coerceIn(0.01f, 0.06f) else threshold
    }
}

data class CapturedSpeechSegment(
    val samples: ShortArray,
    val startedAtMs: Long,
    val endedAtMs: Long,
    val sampleRate: Int = WavWriter.SAMPLE_RATE,
) {
    val durationSeconds: Float
        get() = samples.size.toFloat() / sampleRate
}

/**
 * Clean 3-tap anti-aliased decimation from 48kHz capture PCM to 16kHz Silero VAD input
 * (1536 samples @ 48kHz -> 512 samples @ 16kHz = exact 32ms VAD window).
 */
fun downsample48kTo16k(frame48k: ShortArray): ShortArray {
    val outLen = frame48k.size / 3
    return ShortArray(outLen) { i ->
        val base = i * 3
        val avg = (frame48k[base].toInt() + frame48k[base + 1].toInt() + frame48k[base + 2].toInt()) / 3
        avg.toShort()
    }
}

/**
 * Buffers 16kHz PCM frames (512 samples = 32ms, matching Sherpa-ONNX Silero VAD window),
 * retains a pre-roll window so initial Korean syllables are never clipped, and emits a
 * complete segment after trailing silence or max segment duration.
 */
class SpeechSegmenter(
    private val detector: VadDetector,
    private val sampleRate: Int = WavWriter.SAMPLE_RATE,
    private val preRollFrames: Int = 12, // ~384ms pre-roll
    private val silenceHangoverFrames: Int = 45, // ~1.44s trailing silence
    private val minSpeechFrames: Int = 18, // >= ~0.58s (matches Omi >= 0.5s speaker guard)
    private val maxSegmentFrames: Int = 1875, // ~60s upper bound per chunk
) {
    private val preRoll = ArrayDeque<ShortArray>(preRollFrames + 1)
    private val activeFrames = ArrayList<ShortArray>()
    private var inSpeech = false
    private var speechFrameCount = 0
    private var silenceFrameCount = 0
    private var segmentStartMs = 0L

    val isCurrentlySpeaking: Boolean
        get() = inSpeech

    fun lastAudioLevel(): Float = detector.lastRms()

    fun feed(
        frame: ShortArray,
        nowMs: Long = System.currentTimeMillis(),
        vadFrame: ShortArray = frame,
    ): CapturedSpeechSegment? {
        val copy = frame.copyOf()
        val speech = detector.isSpeech(vadFrame)

        if (!inSpeech) {
            if (speech) {
                inSpeech = true
                speechFrameCount = 1
                silenceFrameCount = 0
                val preRollMs = (preRoll.size * copy.size * 1000L) / sampleRate
                segmentStartMs = nowMs - preRollMs
                activeFrames.clear()
                activeFrames.addAll(preRoll)
                activeFrames.add(copy)
                preRoll.clear()
            } else {
                if (preRoll.size >= preRollFrames) {
                    preRoll.removeFirst()
                }
                preRoll.addLast(copy)
            }
            return null
        }

        activeFrames.add(copy)
        if (speech) {
            speechFrameCount += 1
            silenceFrameCount = 0
        } else {
            silenceFrameCount += 1
        }

        val hitSilenceEnd = silenceFrameCount >= silenceHangoverFrames
        val hitMaxLength = activeFrames.size >= maxSegmentFrames
        if (hitSilenceEnd || hitMaxLength) {
            return finalizeSegment(nowMs)
        }
        return null
    }

    fun flush(nowMs: Long = System.currentTimeMillis()): CapturedSpeechSegment? {
        if (!inSpeech) return null
        return finalizeSegment(nowMs)
    }

    fun reset() {
        preRoll.clear()
        activeFrames.clear()
        inSpeech = false
        speechFrameCount = 0
        silenceFrameCount = 0
        detector.reset()
    }

    private fun finalizeSegment(nowMs: Long): CapturedSpeechSegment? {
        val emitted = if (speechFrameCount >= minSpeechFrames) {
            val totalSamples = activeFrames.sumOf { it.size }
            val merged = ShortArray(totalSamples)
            var offset = 0
            for (chunk in activeFrames) {
                chunk.copyInto(merged, destinationOffset = offset)
                offset += chunk.size
            }
            CapturedSpeechSegment(
                samples = merged,
                startedAtMs = segmentStartMs,
                endedAtMs = nowMs,
                sampleRate = sampleRate,
            )
        } else {
            null
        }
        activeFrames.clear()
        inSpeech = false
        speechFrameCount = 0
        silenceFrameCount = 0
        return emitted
    }
}
