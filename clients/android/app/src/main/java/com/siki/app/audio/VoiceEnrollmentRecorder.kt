package com.siki.app.audio

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext

/**
 * Natural free-talk self-voice enrollment recorder (Omi UX pattern):
 * captures ~30 seconds of relaxed everyday Korean speech to enroll the user's voiceprint.
 */
class VoiceEnrollmentRecorder {
    @SuppressLint("MissingPermission")
    suspend fun recordSeconds(
        targetSeconds: Int = 30,
        onProgress: (elapsedSeconds: Int) -> Unit,
    ): ByteArray = withContext(Dispatchers.IO) {
        val sampleRate = WavWriter.SAMPLE_RATE
        val minBuf = AudioRecord.getMinBufferSize(
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        val recorder = AudioRecord(
            MediaRecorder.AudioSource.MIC,
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            maxOf(minBuf * 2, 4096),
        )

        val totalTargetSamples = sampleRate * targetSeconds
        val captured = ShortArray(totalTargetSamples)
        var offset = 0
        var lastReportedSecond = -1

        try {
            recorder.startRecording()
            val frame = ShortArray(512)
            while (isActive && offset < totalTargetSamples) {
                val read = recorder.read(frame, 0, minOf(frame.size, totalTargetSamples - offset))
                if (read > 0) {
                    frame.copyInto(captured, destinationOffset = offset, startIndex = 0, endIndex = read)
                    offset += read
                    val elapsed = offset / sampleRate
                    if (elapsed != lastReportedSecond) {
                        lastReportedSecond = elapsed
                        onProgress(elapsed)
                    }
                }
            }
        } finally {
            runCatching { recorder.stop() }
            recorder.release()
        }

        val actual = if (offset < captured.size) captured.copyOf(offset) else captured
        WavWriter.encodePcm16ToWav(actual, sampleRate)
    }
}
