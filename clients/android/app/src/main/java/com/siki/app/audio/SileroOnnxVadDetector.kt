package com.siki.app.audio

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import java.io.Closeable
import java.nio.FloatBuffer

/**
 * On-device neural Silero VAD v6 (`silero_vad_v6.onnx`) running via ONNX Runtime Android.
 * Matches faster-whisper's exact v6 tensor contract:
 *   inputs:  input=[1, 576] (64 context + 512 frame), h=[1, 1, 128], c=[1, 1, 128]
 *   outputs: speech_probs=[1], hn=[1, 1, 128], cn=[1, 1, 128]
 */
class SileroOnnxVadDetector(
    context: Context,
    @Volatile var speechThreshold: Float = DEFAULT_SPEECH_THRESHOLD,
) : VadDetector, Closeable {

    private val env: OrtEnvironment = OrtEnvironment.getEnvironment()
    private val session: OrtSession
    private var contextSamples = FloatArray(CONTEXT_SIZE)
    private var hiddenH = FloatArray(STATE_SIZE)
    private var hiddenC = FloatArray(STATE_SIZE)

    @Volatile
    private var lastProb: Float = 0f

    init {
        val modelBytes = context.assets.open(ASSET_MODEL_NAME).use { it.readBytes() }
        val opts = OrtSession.SessionOptions().apply {
            setIntraOpNumThreads(1)
            setInterOpNumThreads(1)
        }
        session = env.createSession(modelBytes, opts)
    }

    @Synchronized
    override fun isSpeech(frame: ShortArray): Boolean {
        if (frame.size != FRAME_SIZE) {
            return false
        }
        val combined = FloatArray(CONTEXT_SIZE + FRAME_SIZE)
        contextSamples.copyInto(combined, destinationOffset = 0)
        for (i in 0 until FRAME_SIZE) {
            combined[CONTEXT_SIZE + i] = frame[i] / 32768.0f
        }
        // Save trailing 64 samples as context for the next 32ms frame
        combined.copyInto(
            destination = contextSamples,
            destinationOffset = 0,
            startIndex = FRAME_SIZE,
            endIndex = CONTEXT_SIZE + FRAME_SIZE,
        )

        val inputTensor = OnnxTensor.createTensor(env, FloatBuffer.wrap(combined), longArrayOf(1L, 576L))
        val hTensor = OnnxTensor.createTensor(env, FloatBuffer.wrap(hiddenH), longArrayOf(1L, 1L, 128L))
        val cTensor = OnnxTensor.createTensor(env, FloatBuffer.wrap(hiddenC), longArrayOf(1L, 1L, 128L))

        try {
            session.run(mapOf("input" to inputTensor, "h" to hTensor, "c" to cTensor)).use { result ->
                val probBuf = (result[0] as OnnxTensor).floatBuffer
                val nextHBuf = (result[1] as OnnxTensor).floatBuffer
                val nextCBuf = (result[2] as OnnxTensor).floatBuffer

                val prob = if (probBuf.remaining() > 0) probBuf.get(0).coerceIn(0f, 1f) else 0f
                lastProb = prob
                if (nextHBuf.remaining() >= STATE_SIZE) {
                    nextHBuf.get(hiddenH, 0, STATE_SIZE)
                }
                if (nextCBuf.remaining() >= STATE_SIZE) {
                    nextCBuf.get(hiddenC, 0, STATE_SIZE)
                }
                return prob >= speechThreshold
            }
        } finally {
            inputTensor.close()
            hTensor.close()
            cTensor.close()
        }
    }

    override fun lastRms(): Float = lastProb

    override fun updateThreshold(threshold: Float) {
        speechThreshold = threshold.coerceIn(0.15f, 0.90f)
    }

    @Synchronized
    override fun reset() {
        contextSamples = FloatArray(CONTEXT_SIZE)
        hiddenH = FloatArray(STATE_SIZE)
        hiddenC = FloatArray(STATE_SIZE)
        lastProb = 0f
    }

    override fun close() {
        runCatching { session.close() }
    }

    companion object {
        const val ASSET_MODEL_NAME = "silero_vad_v6.onnx"
        const val FRAME_SIZE = 512
        const val CONTEXT_SIZE = 64
        const val STATE_SIZE = 128
        const val DEFAULT_SPEECH_THRESHOLD = 0.45f
    }
}
