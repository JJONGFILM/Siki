package com.siki.app

import com.siki.app.audio.EnergyVadDetector
import com.siki.app.audio.SpeechSegmenter
import com.siki.app.audio.VadDetector
import com.siki.app.audio.WavWriter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class ProbabilityStubVad(
    private var threshold: Float = 0.45f,
    private val probProvider: (ShortArray) -> Float,
) : VadDetector {
    private var lastProb = 0f

    override fun isSpeech(frame: ShortArray): Boolean {
        lastProb = probProvider(frame)
        return lastProb >= threshold
    }

    override fun lastRms(): Float = lastProb

    override fun updateThreshold(threshold: Float) {
        this.threshold = threshold
    }
}

class SpeechSegmenterTest {
    @Test
    fun emitsSpeechSegmentAfterTrailingSilence() {
        val segmenter = SpeechSegmenter(
            detector = EnergyVadDetector(rmsThreshold = 0.05f),
            preRollFrames = 2,
            silenceHangoverFrames = 3,
            minSpeechFrames = 4,
            maxSegmentFrames = 100,
        )

        val silence = ShortArray(512) { 0 }
        val speech = ShortArray(512) { 12000 }

        assertNull(segmenter.feed(silence, 1000L))
        assertNull(segmenter.feed(silence, 1032L))

        repeat(6) { idx ->
            assertNull(segmenter.feed(speech, 1100L + idx * 32L))
        }

        assertNull(segmenter.feed(silence, 1300L))
        assertNull(segmenter.feed(silence, 1332L))
        val emitted = segmenter.feed(silence, 1364L)

        assertNotNull(emitted)
        // 2 pre-roll + 6 speech + 3 silence = 11 frames * 512 samples
        assertEquals(11 * 512, emitted!!.samples.size)

        val wav = WavWriter.encodePcm16ToWav(emitted.samples)
        assertTrue(wav.size == 44 + emitted.samples.size * 2)
        assertEquals("RIFF", String(wav.copyOfRange(0, 4), Charsets.US_ASCII))
        assertEquals("WAVE", String(wav.copyOfRange(8, 12), Charsets.US_ASCII))
    }

    @Test
    fun ignoresShortNoiseBurstsUnderMinSpeechFrames() {
        val segmenter = SpeechSegmenter(
            detector = EnergyVadDetector(rmsThreshold = 0.05f),
            preRollFrames = 1,
            silenceHangoverFrames = 2,
            minSpeechFrames = 5,
        )

        val silence = ShortArray(512) { 0 }
        val click = ShortArray(512) { 15000 }

        assertNull(segmenter.feed(click, 1000L))
        assertNull(segmenter.feed(click, 1032L))
        assertNull(segmenter.feed(silence, 1064L))
        assertNull(segmenter.feed(silence, 1096L))
    }

    @Test
    fun respectsAiProbabilityThresholdAndDynamicUpdates() {
        val detector = ProbabilityStubVad(threshold = 0.45f) { frame ->
            if (frame[0] > 1000) 0.72f else 0.12f
        }
        val segmenter = SpeechSegmenter(
            detector = detector,
            preRollFrames = 1,
            silenceHangoverFrames = 2,
            minSpeechFrames = 3,
            maxSegmentFrames = 20,
        )

        val noiseFrame = ShortArray(512) { 200 }
        val voiceFrame = ShortArray(512) { 5000 }

        assertNull(segmenter.feed(noiseFrame, 1000L))
        assertEquals(0.12f, segmenter.lastAudioLevel(), 0.001f)

        // Raise threshold above 0.72f -> voiceFrame ignored
        detector.updateThreshold(0.80f)
        repeat(4) { assertNull(segmenter.feed(voiceFrame, 1100L + it * 32L)) }
        assertNull(segmenter.flush(1300L))

        // Lower threshold to 0.45f -> voiceFrame captured cleanly
        detector.updateThreshold(0.45f)
        assertNull(segmenter.feed(noiseFrame, 2000L))
        repeat(4) { assertNull(segmenter.feed(voiceFrame, 2100L + it * 32L)) }
        assertNull(segmenter.feed(noiseFrame, 2300L))
        val captured = segmenter.feed(noiseFrame, 2332L)
        assertNotNull(captured)
        assertEquals(7 * 512, captured!!.samples.size)
    }
}
