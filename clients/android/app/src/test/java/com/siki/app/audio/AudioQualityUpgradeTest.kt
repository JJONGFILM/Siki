package com.siki.app.audio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.sin
import kotlin.math.sqrt

class AudioQualityUpgradeTest {
    @Test
    fun downsample48kTo16kPreservesLengthAndLowFreqSignal() {
        val frame48k = ShortArray(1536) { i ->
            (sin(2.0 * PI * 400.0 * i / 48_000.0) * 12_000.0).toInt().toShort()
        }
        val frame16k = downsample48kTo16k(frame48k)
        assertEquals(512, frame16k.size)
        val rms = sqrt(frame16k.map { (it / 32768.0) * (it / 32768.0) }.average())
        assertTrue("Expected clear speech RMS after 3:1 decimation, got $rms", rms > 0.22)
    }

    @Test
    fun percentileNormalizerBoostsQuietSpeechDespiteFullScaleTapSpike() {
        val sr = 48_000
        // 2 seconds of quiet speech (~0.035 RMS, matching chk_5a6f113487e242.m4a) + 1ms 32767 tap spike
        val samples = ShortArray(sr * 2) { i ->
            (sin(2.0 * PI * 250.0 * i / sr) * 1600.0).toInt().toShort()
        }
        for (i in 1000 until 1048) {
            samples[i] = Short.MAX_VALUE
        }

        val boosted = AudioCompressor.normalizeQuietSpeech(samples, sampleRate = sr)
        // Measure RMS in the second half (away from the tap spike)
        val beforeRms = sqrt(samples.drop(sr).map { (it / 32768.0) * (it / 32768.0) }.average())
        val afterRms = sqrt(boosted.drop(sr).map { (it / 32768.0) * (it / 32768.0) }.average())

        assertTrue("Quiet speech should be boosted significantly (before=$beforeRms, after=$afterRms)", afterRms > beforeRms * 3.0)
        assertTrue("Boosted speech should land in clear audible range ($afterRms)", afterRms in 0.10..0.25)
    }

    @Test
    fun percentileNormalizerLeavesNearSilenceUntouched() {
        val silence = ShortArray(48_000) { i -> ((i % 5) - 2).toShort() }
        val out = AudioCompressor.normalizeQuietSpeech(silence, sampleRate = 48_000)
        assertEquals(silence.toList(), out.toList())
    }
}
