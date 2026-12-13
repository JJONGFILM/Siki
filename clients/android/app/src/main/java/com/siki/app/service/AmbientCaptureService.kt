package com.siki.app.service

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioRecordingConfiguration
import android.media.MediaRecorder
import android.media.MicrophoneDirection
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import com.siki.app.SikiApp
import com.siki.app.audio.AudioCompressor
import com.siki.app.audio.EnergyVadDetector
import com.siki.app.audio.SileroOnnxVadDetector
import com.siki.app.audio.SpeechSegmenter
import com.siki.app.audio.VadDetector
import com.siki.app.audio.WavWriter
import com.siki.app.audio.downsample48kTo16k
import com.siki.app.data.ServerConfigStore
import com.siki.app.data.SikiApiClient
import com.siki.app.data.WalChunkQueue
import com.siki.app.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import java.io.Closeable
import java.util.Locale
import java.util.UUID

data class CaptureRuntimeState(
    val isRunning: Boolean = false,
    val isPaused: Boolean = false,
    val isYieldedForCall: Boolean = false,
    val isSpeaking: Boolean = false,
    val speechProbability: Float = 0f,
    val vadEngineName: String = "AI Silero VAD v6",
    val capturedCount: Int = 0,
    val pendingWalCount: Int = 0,
    val lastStatusText: String = "대기 중",
)

/**
 * Always-on Android ForegroundService (microphone) built for production reliability:
 * - On-device neural Silero VAD v6 (`silero_vad_v6.onnx`) ignores street/cafe/music noise
 * - Hardware AAC/M4A compression cuts 5G mobile upload size by ~8-10x (with WAV fallback)
 * - Partial WakeLock keeps the audio loop alive across screen lock / Doze
 * - Auto-yields & releases mic during phone calls or competing recorders, then auto-resumes
 * - Offline WAL durability + immediate upload + WorkManager retry + Tier 3 approval polling
 */
class AmbientCaptureService : Service() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private lateinit var configStore: ServerConfigStore
    private lateinit var walQueue: WalChunkQueue
    private lateinit var apiClient: SikiApiClient
    private lateinit var audioManager: AudioManager

    @Volatile
    private var audioRecord: AudioRecord? = null
    @Volatile
    private var captureSampleRate: Int = HD_SAMPLE_RATE
    private var captureThread: Thread? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var vadDetector: VadDetector? = null
    private var vadEngineName: String = "AI Silero VAD v6"
    private var sessionId: String = ""
    private var capturedCount: Int = 0

    @Volatile
    private var running = false

    @Volatile
    private var paused = false

    @Volatile
    private var silencedBySystem = false

    private val recordingCallback = object : AudioManager.AudioRecordingCallback() {
        override fun onRecordingConfigChanged(configs: List<AudioRecordingConfiguration>) {
            val mySessionId = audioRecord?.audioSessionId ?: return
            val mine = configs.firstOrNull { it.clientAudioSessionId == mySessionId }
            // Only yield when Android OS ACTUALLY silences our recording session (not on passive hotword sessions!)
            silencedBySystem = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && mine != null) {
                mine.isClientSilenced
            } else {
                false
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        configStore = ServerConfigStore(applicationContext)
        walQueue = WalChunkQueue(applicationContext)
        apiClient = SikiApiClient(configStore)
        audioManager = getSystemService(AudioManager::class.java)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_START -> startAmbientCapture()
            ACTION_PAUSE -> {
                paused = true
                refreshState("일시정지됨 (마이크 대기)", isSpeaking = false, prob = 0f)
                updateNotification()
            }
            ACTION_RESUME -> {
                paused = false
                refreshState("AI 목소리 감지 중", isSpeaking = false, prob = 0f)
                updateNotification()
            }
            ACTION_UPDATE_THRESHOLD -> {
                val next = intent.getFloatExtra(EXTRA_THRESHOLD, configStore.load().vadThreshold)
                vadDetector?.updateThreshold(next)
            }
            ACTION_UPDATE_MIC_MODE -> {
                val directional = intent.getBooleanExtra(EXTRA_MIC_DIRECTIONAL, configStore.load().micDirectional)
                audioRecord?.let { rec -> applyMicrophoneDirection(rec, directional) }
                val modeLabel = if (directional) "지향성" else "무지향성"
                refreshState("마이크 모드 변경됨 (${captureSampleRate / 1000}kHz HD · $modeLabel)", isSpeaking = false, prob = 0f)
                updateNotification()
            }
            ACTION_FORGET_5M -> {
                serviceScope.launch {
                    val localRemoved = walQueue.forgetRecentLocal(minutes = 5)
                    val remoteRes = apiClient.forgetRecent(minutes = 5)
                    val msg = if (remoteRes.isSuccess) {
                        "최근 5분 삭제 완료 (로컬 ${localRemoved}건 + 서버 반영)"
                    } else {
                        "로컬 최근 5분 삭제 완료 (${localRemoved}건, 서버 재연결 필요)"
                    }
                    refreshState(msg, isSpeaking = false, prob = 0f)
                    updateNotification()
                }
            }
            ACTION_STOP -> {
                stopAmbientCapture()
                stopSelf()
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        stopAmbientCapture()
        serviceScope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun isCallOrCommunicationActive(): Boolean {
        val mode = audioManager.mode
        return mode == AudioManager.MODE_RINGTONE ||
            mode == AudioManager.MODE_IN_CALL ||
            mode == AudioManager.MODE_IN_COMMUNICATION
    }

    @SuppressLint("MissingPermission")
    private fun createAndStartRecorder(): AudioRecord? {
        // Prefer crisp 48kHz capture (preserves >3.5kHz Korean consonants ㅅ/ㅈ/ㅊ/ㅎ);
        // gracefully fall back to 16kHz only if a device rejects 48kHz.
        for (rate in intArrayOf(HD_SAMPLE_RATE, WavWriter.SAMPLE_RATE)) {
            val minBuf = AudioRecord.getMinBufferSize(
                rate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
            )
            if (minBuf <= 0) continue
            val recorder = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                rate,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minBuf * 2, (rate / 16_000) * 4096),
            )
            if (recorder.state != AudioRecord.STATE_INITIALIZED) {
                recorder.release()
                continue
            }
            val started = runCatching {
                recorder.startRecording()
                true
            }.getOrDefault(false)
            if (started) {
                captureSampleRate = rate
                applyMicrophoneDirection(recorder, configStore.load().micDirectional)
                return recorder
            }
            recorder.release()
        }
        return null
    }

    private fun applyMicrophoneDirection(recorder: AudioRecord, directional: Boolean) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return
        runCatching {
            if (directional) {
                recorder.setPreferredMicrophoneDirection(MicrophoneDirection.MIC_DIRECTION_TOWARDS_USER)
                recorder.setPreferredMicrophoneFieldDimension(0.75f)
            } else {
                recorder.setPreferredMicrophoneDirection(MicrophoneDirection.MIC_DIRECTION_UNSPECIFIED)
                recorder.setPreferredMicrophoneFieldDimension(-0.5f)
            }
        }
    }

    private fun releaseRecorder() {
        val rec = audioRecord
        audioRecord = null
        runCatching { rec?.stop() }
        runCatching { rec?.release() }
    }

    private fun createVadDetector(threshold: Float): VadDetector {
        val silero = runCatching {
            SileroOnnxVadDetector(applicationContext, speechThreshold = threshold)
        }.getOrNull()
        return if (silero != null) {
            vadEngineName = "AI Silero VAD v6"
            silero
        } else {
            vadEngineName = "Energy VAD (폴백)"
            EnergyVadDetector().apply { updateThreshold(threshold) }
        }
    }

    @SuppressLint("MissingPermission", "WakelockTimeout")
    private fun startAmbientCapture() {
        if (running) return
        sessionId = "sess_${UUID.randomUUID().toString().replace("-", "").take(12)}"
        running = true
        paused = false
        silencedBySystem = false

        val notification = buildNotification("AI 목소리 감지 중")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }

        val pm = getSystemService(PowerManager::class.java)
        wakeLock = pm?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Siki::AmbientCapture")?.apply {
            setReferenceCounted(false)
            acquire()
        }

        audioManager.registerAudioRecordingCallback(recordingCallback, null)
        ApprovalPollingWorker.schedulePeriodic(applicationContext)
        ChunkUploadWorker.schedule(applicationContext)

        val cfg = configStore.load()
        val detector = createVadDetector(cfg.vadThreshold)
        vadDetector = detector
        var activeSampleRate = HD_SAMPLE_RATE
        var segmenter = SpeechSegmenter(
            detector = detector,
            sampleRate = activeSampleRate,
            minSpeechFrames = 10, // ~320ms active speech (+ pre-roll/hangover >= 1.2s clip)
        )

        captureThread = Thread({
            var frame = ShortArray(SileroOnnxVadDetector.FRAME_SIZE * 3) // 1536 samples = 32ms @ 48kHz
            var lastMeterEmitMs = 0L
            var yielded = false
            var yieldStartedAtMs = 0L

            while (running) {
                val inCall = isCallOrCommunicationActive()
                val shouldYield = inCall || silencedBySystem
                if (shouldYield) {
                    if (!yielded) {
                        yielded = true
                        yieldStartedAtMs = System.currentTimeMillis()
                        val tail = segmenter.flush()
                        if (tail != null && !paused) {
                            persistAndUpload(tail.startedAtMs, tail.endedAtMs, tail.durationSeconds, tail.samples, tail.sampleRate)
                        }
                        segmenter.reset()
                        releaseRecorder()
                        refreshState(
                            "📞 통화/다른 앱 마이크 사용 중 (끝나면 자동 재개)",
                            isSpeaking = false,
                            prob = 0f,
                            isYielded = true,
                        )
                        updateNotification()
                    }
                    // If not in a phone call, probe re-acquiring mic every 3s so transient silencing recovers cleanly
                    if (!inCall && (System.currentTimeMillis() - yieldStartedAtMs) >= 3000L) {
                        silencedBySystem = false
                        continue
                    }
                    runCatching { Thread.sleep(1000L) }
                    continue
                }

                if (audioRecord == null) {
                    if (yielded) {
                        runCatching { Thread.sleep(1500L) }
                        if (!running || isCallOrCommunicationActive()) continue
                    }
                    val rec = createAndStartRecorder()
                    if (rec == null) {
                        refreshState("마이크 재연결 대기 중...", isSpeaking = false, prob = 0f, isYielded = true)
                        runCatching { Thread.sleep(2000L) }
                        continue
                    }
                    audioRecord = rec
                    if (captureSampleRate != activeSampleRate) {
                        activeSampleRate = captureSampleRate
                        val ratio = activeSampleRate / WavWriter.SAMPLE_RATE
                        frame = ShortArray(SileroOnnxVadDetector.FRAME_SIZE * maxOf(1, ratio))
                        segmenter = SpeechSegmenter(
                            detector = vadDetector ?: detector,
                            sampleRate = activeSampleRate,
                            minSpeechFrames = 10,
                        )
                    }
                    silencedBySystem = false
                    val modeLabel = if (configStore.load().micDirectional) "지향성" else "무지향성"
                    val rateLabel = "${activeSampleRate / 1000}kHz HD · $modeLabel"
                    if (yielded) {
                        yielded = false
                        refreshState("AI 목소리 감지 자동 재개됨 ($rateLabel)", isSpeaking = false, prob = 0f, isYielded = false)
                        updateNotification()
                    } else {
                        refreshState("AI 목소리 감지 중 ($rateLabel · 화면 꺼져도 유지)", isSpeaking = false, prob = 0f, isYielded = false)
                    }
                }

                val rec = audioRecord ?: continue
                val read = rec.read(frame, 0, frame.size)
                if (read < 0) {
                    silencedBySystem = true
                    continue
                }
                if (read < frame.size) continue

                if (paused) {
                    segmenter.reset()
                    continue
                }

                val vadFrame = if (activeSampleRate == HD_SAMPLE_RATE) downsample48kTo16k(frame) else frame
                val segment = try {
                    segmenter.feed(frame, vadFrame = vadFrame)
                } catch (err: Throwable) {
                    // Never let capture thread die silently: switch cleanly to Energy fallback & surface reason
                    runCatching { (vadDetector as? Closeable)?.close() }
                    val fallback = EnergyVadDetector().apply { updateThreshold(configStore.load().vadThreshold) }
                    vadDetector = fallback
                    vadEngineName = "Energy VAD (자동복구)"
                    segmenter = SpeechSegmenter(
                        detector = fallback,
                        sampleRate = activeSampleRate,
                        minSpeechFrames = 10,
                    )
                    refreshState("AI VAD 자동복구: ${err.javaClass.simpleName}", isSpeaking = false, prob = 0f)
                    null
                }

                val nowMs = System.currentTimeMillis()
                if (nowMs - lastMeterEmitMs >= 150L) {
                    lastMeterEmitMs = nowMs
                    val current = _state.value
                    _state.value = current.copy(
                        isSpeaking = segmenter.isCurrentlySpeaking,
                        speechProbability = segmenter.lastAudioLevel(),
                        vadEngineName = vadEngineName,
                    )
                }

                if (segment != null) {
                    persistAndUpload(segment.startedAtMs, segment.endedAtMs, segment.durationSeconds, segment.samples, segment.sampleRate)
                }
            }

            val tail = segmenter.flush()
            if (tail != null && !paused) {
                persistAndUpload(tail.startedAtMs, tail.endedAtMs, tail.durationSeconds, tail.samples, tail.sampleRate)
            }
            releaseRecorder()
        }, "SikiAudioCaptureThread").apply { start() }
    }

    private fun persistAndUpload(
        startedAtMs: Long,
        endedAtMs: Long,
        durationSeconds: Float,
        samples: ShortArray,
        sampleRate: Int,
    ) {
        val encoded = AudioCompressor.compressOrFallbackWav(samples, cacheDir, sampleRate = sampleRate)
        val queued = walQueue.enqueue(
            sessionId = sessionId,
            startedAtMs = startedAtMs,
            endedAtMs = endedAtMs,
            durationSeconds = durationSeconds,
            audioBytes = encoded.bytes,
            extension = encoded.extension,
            mimeType = encoded.mimeType,
        )
        capturedCount += 1
        val durLabel = String.format(Locale.US, "%.1f", durationSeconds)
        val sizeKb = maxOf(1, encoded.bytes.size / 1024)
        refreshState("저장 (${durLabel}초 · ${sizeKb}KB ${encoded.extension}) 전송 중...", isSpeaking = false, prob = 0f)
        updateNotification()

        serviceScope.launch {
            val res = apiClient.uploadChunk(queued)
            if (res.isSuccess) {
                walQueue.markUploaded(queued)
                refreshState("전송 완료 (${durLabel}초 · ${sizeKb}KB)", isSpeaking = false, prob = 0f)
                ApprovalPollingWorker.checkSoon(applicationContext, delaySeconds = 12L)
            } else {
                ChunkUploadWorker.schedule(applicationContext)
                refreshState("오프라인 보관 (${durLabel}초 · ${sizeKb}KB) 재전송 대기", isSpeaking = false, prob = 0f)
            }
            updateNotification()
        }
    }

    private fun stopAmbientCapture() {
        running = false
        runCatching { audioManager.unregisterAudioRecordingCallback(recordingCallback) }
        releaseRecorder()
        captureThread = null
        runCatching { (vadDetector as? Closeable)?.close() }
        vadDetector = null
        runCatching {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        }
        wakeLock = null
        _state.value = CaptureRuntimeState(
            isRunning = false,
            isPaused = false,
            isYieldedForCall = false,
            isSpeaking = false,
            speechProbability = 0f,
            vadEngineName = vadEngineName,
            capturedCount = capturedCount,
            pendingWalCount = walQueue.listPending().size,
            lastStatusText = "중지됨",
        )
    }

    private fun refreshState(
        statusText: String,
        isSpeaking: Boolean,
        prob: Float,
        isYielded: Boolean = _state.value.isYieldedForCall,
    ) {
        _state.value = CaptureRuntimeState(
            isRunning = running,
            isPaused = paused,
            isYieldedForCall = isYielded,
            isSpeaking = isSpeaking,
            speechProbability = prob,
            vadEngineName = vadEngineName,
            capturedCount = capturedCount,
            pendingWalCount = walQueue.listPending().size,
            lastStatusText = statusText,
        )
    }

    private fun updateNotification() {
        val state = _state.value
        val manager = getSystemService(NotificationManager::class.java) ?: return
        manager.notify(NOTIFICATION_ID, buildNotification(state.lastStatusText))
    }

    private fun buildNotification(contentText: String): Notification {
        val openIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE,
        )

        val toggleAction = if (paused) ACTION_RESUME else ACTION_PAUSE
        val toggleLabel = if (paused) "재개" else "일시정지"
        val togglePending = PendingIntent.getService(
            this,
            1,
            Intent(this, AmbientCaptureService::class.java).setAction(toggleAction),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        val forgetPending = PendingIntent.getService(
            this,
            2,
            Intent(this, AmbientCaptureService::class.java).setAction(ACTION_FORGET_5M),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )

        val title = when {
            paused -> "Siki 일시정지됨"
            _state.value.isYieldedForCall -> "Siki 통화/타 앱 양보 중"
            else -> "Siki 상시 녹음 켜짐 ($vadEngineName)"
        }

        return NotificationCompat.Builder(this, SikiApp.CHANNEL_CAPTURE)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(title)
            .setContentText(contentText)
            .setContentIntent(openIntent)
            .setOngoing(true)
            .addAction(0, toggleLabel, togglePending)
            .addAction(0, "최근 5분 삭제", forgetPending)
            .build()
    }

    companion object {
        const val ACTION_START = "com.siki.app.ACTION_START"
        const val ACTION_PAUSE = "com.siki.app.ACTION_PAUSE"
        const val ACTION_RESUME = "com.siki.app.ACTION_RESUME"
        const val ACTION_UPDATE_THRESHOLD = "com.siki.app.ACTION_UPDATE_THRESHOLD"
        const val ACTION_UPDATE_MIC_MODE = "com.siki.app.ACTION_UPDATE_MIC_MODE"
        const val ACTION_FORGET_5M = "com.siki.app.ACTION_FORGET_5M"
        const val ACTION_STOP = "com.siki.app.ACTION_STOP"
        const val EXTRA_THRESHOLD = "threshold"
        const val EXTRA_MIC_DIRECTIONAL = "mic_directional"
        private const val HD_SAMPLE_RATE = 48_000
        private const val NOTIFICATION_ID = 1001

        private val _state = MutableStateFlow(CaptureRuntimeState())
        val state: StateFlow<CaptureRuntimeState> = _state

        fun sendAction(context: Context, action: String) {
            val intent = Intent(context, AmbientCaptureService::class.java).setAction(action)
            if (action == ACTION_START) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun updateThreshold(context: Context, threshold: Float) {
            val intent = Intent(context, AmbientCaptureService::class.java)
                .setAction(ACTION_UPDATE_THRESHOLD)
                .putExtra(EXTRA_THRESHOLD, threshold)
            context.startService(intent)
        }

        fun updateMicMode(context: Context, directional: Boolean) {
            val intent = Intent(context, AmbientCaptureService::class.java)
                .setAction(ACTION_UPDATE_MIC_MODE)
                .putExtra(EXTRA_MIC_DIRECTIONAL, directional)
            context.startService(intent)
        }
    }
}
