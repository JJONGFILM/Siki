package com.siki.app.audio

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.media.MediaMuxer
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.sqrt
import kotlin.math.tanh

data class EncodedAudio(
    val bytes: ByteArray,
    val extension: String,
    val mimeType: String,
)

/**
 * Compresses 48kHz/16kHz 16-bit mono PCM speech segments into crisp AAC-LC M4A (96kbps)
 * using Android's hardware MediaCodec + MediaMuxer, with lossless WAV fallback.
 */
object AudioCompressor {
    private const val BIT_RATE = 96_000
    private const val TIMEOUT_US = 10_000L

    /**
     * Percentile frame-RMS loudness normalization with smooth soft limiting.
     * Unlike naive max-peak normalization, a brief 1ms phone-touch tap hitting peak=1.0
     * will NOT suppress gain on the real spoken Korean syllables.
     */
    fun normalizeQuietSpeech(samples: ShortArray, sampleRate: Int = WavWriter.SAMPLE_RATE): ShortArray {
        if (samples.isEmpty()) return samples
        val frameSize = maxOf(160, (sampleRate * 30) / 1000) // 30ms frames
        val frameCount = samples.size / frameSize
        if (frameCount <= 0) return samples

        val frameRms = FloatArray(frameCount)
        for (f in 0 until frameCount) {
            var sumSq = 0.0
            val start = f * frameSize
            for (i in start until start + frameSize) {
                val v = samples[i] / 32768.0
                sumSq += v * v
            }
            frameRms[f] = sqrt(sumSq / frameSize).toFloat()
        }
        frameRms.sort()

        // 95th-percentile active-speech RMS ignores brief 1ms tap spikes & silence gaps
        val p95Idx = ((frameCount - 1) * 95) / 100
        val speechRms = frameRms[p95Idx]

        // Don't amplify near-silence (< -42 dBFS) or already-loud speech (>= 0.14 RMS)
        if (speechRms < 0.008f || speechRms >= 0.14f) return samples

        val targetRms = 0.16f
        val gain = minOf(6.0f, targetRms / speechRms)
        if (gain <= 1.15f) return samples

        // Apply gain with smooth soft-knee tanh limiter above 0.80 so impulsive taps never clip harshly
        val knee = 0.80
        return ShortArray(samples.size) { i ->
            val x = (samples[i] / 32768.0) * gain
            val limited = if (abs(x) <= knee) {
                x
            } else {
                val sign = if (x >= 0.0) 1.0 else -1.0
                sign * (knee + (1.0 - knee) * tanh((abs(x) - knee) / (1.0 - knee)))
            }
            (limited * 32767.0).toInt().coerceIn(Short.MIN_VALUE.toInt(), Short.MAX_VALUE.toInt()).toShort()
        }
    }

    fun compressOrFallbackWav(
        samples: ShortArray,
        cacheDir: File,
        sampleRate: Int = WavWriter.SAMPLE_RATE,
    ): EncodedAudio {
        val normalized = normalizeQuietSpeech(samples, sampleRate)
        val m4a = runCatching { encodeAacM4a(normalized, cacheDir, sampleRate) }.getOrNull()
        if (m4a != null && m4a.size > 128) {
            return EncodedAudio(bytes = m4a, extension = ".m4a", mimeType = "audio/mp4")
        }
        return EncodedAudio(
            bytes = WavWriter.encodePcm16ToWav(normalized, sampleRate),
            extension = ".wav",
            mimeType = "audio/wav",
        )
    }

    private fun encodeAacM4a(samples: ShortArray, cacheDir: File, sampleRate: Int): ByteArray {
        val pcmBytes = ByteBuffer.allocate(samples.size * 2).order(ByteOrder.LITTLE_ENDIAN).apply {
            for (s in samples) putShort(s)
        }.array()

        val tmpFile = File.createTempFile("siki_aac_", ".m4a", cacheDir)
        val format = MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, sampleRate, 1).apply {
            setInteger(MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC)
            setInteger(MediaFormat.KEY_BIT_RATE, BIT_RATE)
            setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, 16 * 1024)
        }

        val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
        val muxer = MediaMuxer(tmpFile.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
        var trackIndex = -1
        var muxerStarted = false
        var muxerReleased = false

        try {
            codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            codec.start()

            val bufferInfo = MediaCodec.BufferInfo()
            var inputOffset = 0
            var totalSamplesFed = 0L
            var inputDone = false
            var outputDone = false

            while (!outputDone) {
                if (!inputDone) {
                    val inIdx = codec.dequeueInputBuffer(TIMEOUT_US)
                    if (inIdx >= 0) {
                        val inBuf = codec.getInputBuffer(inIdx)!!
                        inBuf.clear()
                        val remaining = pcmBytes.size - inputOffset
                        if (remaining <= 0) {
                            codec.queueInputBuffer(
                                inIdx,
                                0,
                                0,
                                (totalSamplesFed * 1_000_000L) / sampleRate,
                                MediaCodec.BUFFER_FLAG_END_OF_STREAM,
                            )
                            inputDone = true
                        } else {
                            val toWrite = minOf(remaining, inBuf.capacity())
                            inBuf.put(pcmBytes, inputOffset, toWrite)
                            val ptsUs = (totalSamplesFed * 1_000_000L) / sampleRate
                            codec.queueInputBuffer(inIdx, 0, toWrite, ptsUs, 0)
                            inputOffset += toWrite
                            totalSamplesFed += toWrite / 2
                        }
                    }
                }

                val outIdx = codec.dequeueOutputBuffer(bufferInfo, TIMEOUT_US)
                when {
                    outIdx == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        trackIndex = muxer.addTrack(codec.outputFormat)
                        muxer.start()
                        muxerStarted = true
                    }
                    outIdx >= 0 -> {
                        val outBuf = codec.getOutputBuffer(outIdx)!!
                        val isConfig = (bufferInfo.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG) != 0
                        if (!isConfig && bufferInfo.size > 0 && muxerStarted) {
                            outBuf.position(bufferInfo.offset)
                            outBuf.limit(bufferInfo.offset + bufferInfo.size)
                            muxer.writeSampleData(trackIndex, outBuf, bufferInfo)
                        }
                        codec.releaseOutputBuffer(outIdx, false)
                        if ((bufferInfo.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                            outputDone = true
                        }
                    }
                }
            }

            // MUST stop & release MediaMuxer BEFORE reading bytes so the MP4 `moov` header is flushed!
            if (muxerStarted) {
                muxer.stop()
                muxerStarted = false
            }
            muxer.release()
            muxerReleased = true
            return tmpFile.readBytes()
        } finally {
            runCatching { codec.stop() }
            runCatching { codec.release() }
            if (muxerStarted) {
                runCatching { muxer.stop() }
            }
            if (!muxerReleased) {
                runCatching { muxer.release() }
            }
            tmpFile.delete()
        }
    }
}
