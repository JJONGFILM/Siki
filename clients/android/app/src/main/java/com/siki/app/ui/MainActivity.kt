package com.siki.app.ui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.siki.app.BuildConfig
import com.siki.app.audio.AudioClipPlayer
import com.siki.app.audio.VoiceEnrollmentRecorder
import com.siki.app.data.AppReleaseInfo
import com.siki.app.data.AppUpdater
import com.siki.app.data.PendingHandoffItem
import com.siki.app.data.ServerConfigStore
import com.siki.app.data.SikiApiClient
import com.siki.app.data.SpeechMemorySnapshot
import com.siki.app.data.TranscriptCardItem
import com.siki.app.service.AmbientCaptureService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale

class MainActivity : ComponentActivity() {
    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { /* handled via UI check */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestInitialPermissions()

        val configStore = ServerConfigStore(applicationContext)
        val apiClient = SikiApiClient(configStore)
        val appUpdater = AppUpdater(configStore)
        val enrollmentRecorder = VoiceEnrollmentRecorder()

        setContent {
            MaterialTheme {
                SikiHomeScreen(
                    configStore = configStore,
                    apiClient = apiClient,
                    appUpdater = appUpdater,
                    enrollmentRecorder = enrollmentRecorder,
                    hasMicPermission = { hasMicPermission() },
                    isIgnoringBatteryOptimizations = { isIgnoringBatteryOptimizations() },
                    onRequestPermissions = { requestInitialPermissions() },
                    onRequestBatteryExemption = { requestBatteryOptimizationExemption() },
                    onLaunchInstaller = { apkFile -> appUpdater.launchInstaller(this, apkFile) },
                    onStartCapture = {
                        AmbientCaptureService.sendAction(this, AmbientCaptureService.ACTION_START)
                    },
                    onTogglePause = { isPaused ->
                        val act = if (isPaused) AmbientCaptureService.ACTION_RESUME else AmbientCaptureService.ACTION_PAUSE
                        AmbientCaptureService.sendAction(this, act)
                    },
                    onThresholdChanged = { next ->
                        configStore.setVadThreshold(next)
                        if (AmbientCaptureService.state.value.isRunning) {
                            AmbientCaptureService.updateThreshold(this, next)
                        }
                    },
                    onMicModeChanged = { directional ->
                        configStore.setMicDirectional(directional)
                        if (AmbientCaptureService.state.value.isRunning) {
                            AmbientCaptureService.updateMicMode(this, directional)
                        }
                    },
                    onForget5m = {
                        AmbientCaptureService.sendAction(this, AmbientCaptureService.ACTION_FORGET_5M)
                    },
                    onStopCapture = {
                        AmbientCaptureService.sendAction(this, AmbientCaptureService.ACTION_STOP)
                    },
                )
            }
        }
    }

    private fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    private fun isIgnoringBatteryOptimizations(): Boolean {
        val pm = getSystemService(PowerManager::class.java) ?: return true
        return pm.isIgnoringBatteryOptimizations(packageName)
    }

    @SuppressLint("BatteryLife")
    private fun requestBatteryOptimizationExemption() {
        val intent = Intent(
            Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
            Uri.parse("package:$packageName"),
        )
        runCatching { startActivity(intent) }
    }

    private fun requestInitialPermissions() {
        val perms = buildList {
            add(Manifest.permission.RECORD_AUDIO)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                add(Manifest.permission.POST_NOTIFICATIONS)
            }
        }
        permissionLauncher.launch(perms.toTypedArray())
    }
}

@Composable
private fun SikiHomeScreen(
    configStore: ServerConfigStore,
    apiClient: SikiApiClient,
    appUpdater: AppUpdater,
    enrollmentRecorder: VoiceEnrollmentRecorder,
    hasMicPermission: () -> Boolean,
    isIgnoringBatteryOptimizations: () -> Boolean,
    onRequestPermissions: () -> Unit,
    onRequestBatteryExemption: () -> Unit,
    onLaunchInstaller: (java.io.File) -> Boolean,
    onStartCapture: () -> Unit,
    onTogglePause: (Boolean) -> Unit,
    onThresholdChanged: (Float) -> Unit,
    onMicModeChanged: (Boolean) -> Unit,
    onForget5m: () -> Unit,
    onStopCapture: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val lifecycleOwner = LocalLifecycleOwner.current
    val captureState by AmbientCaptureService.state.collectAsState()
    val initial = remember { configStore.load() }

    var serverUrl by remember { mutableStateOf(initial.serverUrl) }
    var apiKey by remember { mutableStateOf(initial.apiKey) }
    var vadThreshold by remember { mutableFloatStateOf(initial.vadThreshold) }
    var micDirectional by remember { mutableStateOf(initial.micDirectional) }
    var voiceEnrolled by remember { mutableStateOf(initial.selfVoiceEnrolled) }
    var batteryExempt by remember { mutableStateOf(isIgnoringBatteryOptimizations()) }
    var statusBanner by remember { mutableStateOf("서버 연결 확인 중...") }

    var enrolling by remember { mutableStateOf(false) }
    var enrollSeconds by remember { mutableIntStateOf(0) }
    var pendingApprovals by remember { mutableStateOf<List<PendingHandoffItem>>(emptyList()) }
    var proactiveBriefings by remember { mutableStateOf<List<PendingHandoffItem>>(emptyList()) }
    var runningPrepId by remember { mutableStateOf<String?>(null) }
    var recentTranscripts by remember { mutableStateOf<List<TranscriptCardItem>>(emptyList()) }
    var speechMemory by remember { mutableStateOf<SpeechMemorySnapshot?>(null) }
    var availableUpdate by remember { mutableStateOf<AppReleaseInfo?>(null) }
    var downloadingUpdate by remember { mutableStateOf(false) }
    var downloadPercent by remember { mutableIntStateOf(0) }
    val clipPlayer = remember { AudioClipPlayer() }
    var playingChunkId by remember { mutableStateOf<String?>(null) }
    var loadingAudioChunkId by remember { mutableStateOf<String?>(null) }
    val appContext = androidx.compose.ui.platform.LocalContext.current

    fun syncDashboard() {
        scope.launch {
            val health = withContext(Dispatchers.IO) { apiClient.checkHealth() }
            health.onSuccess { json ->
                val enrolled = json.optBoolean("self_voice_enrolled", voiceEnrolled)
                voiceEnrolled = enrolled
                configStore.setVoiceEnrolled(enrolled)
                statusBanner = "✅ 서버 연결됨 (${json.optString("stt_backend")}) · 동기화 완료"
            }.onFailure {
                statusBanner = "⚠️ 서버 연결 실패: ${it.message}"
            }
            withContext(Dispatchers.IO) { appUpdater.checkLatest() }.onSuccess { rel ->
                availableUpdate = if (rel != null && rel.isNewerThanCurrent) rel else null
            }
            withContext(Dispatchers.IO) { apiClient.getSpeechMemory(15) }.onSuccess { speechMemory = it }
            withContext(Dispatchers.IO) { apiClient.listRecentTranscripts(6) }.onSuccess { recentTranscripts = it }
            withContext(Dispatchers.IO) { apiClient.listProactiveBriefings(6) }.onSuccess { proactiveBriefings = it }
            withContext(Dispatchers.IO) { apiClient.listPendingApprovals() }.onSuccess { pendingApprovals = it }
        }
    }

    // Automatically refresh battery exemption & dashboard whenever returning to Siki
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                batteryExempt = isIgnoringBatteryOptimizations()
                syncDashboard()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose {
            lifecycleOwner.lifecycle.removeObserver(observer)
            clipPlayer.stop()
        }
    }

    // Auto-refresh transcripts & pending approvals shortly after a new speech chunk is captured
    LaunchedEffect(captureState.capturedCount) {
        if (captureState.capturedCount > 0) {
            delay(4_000L)
            syncDashboard()
        }
    }

    Scaffold { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(16.dp)
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("Siki v${BuildConfig.VERSION_NAME}", style = MaterialTheme.typography.headlineMedium)
                OutlinedButton(onClick = { syncDashboard() }) {
                    Text("🔄 새로고침")
                }
            }
            Text(statusBanner, style = MaterialTheme.typography.bodyMedium)

            // 0. 1-Tap In-App OTA Update Card (shown automatically whenever server has newer APK)
            val update = availableUpdate
            if (update != null) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            "🆕 새 버전 v${update.versionName} 업데이트 가능!",
                            style = MaterialTheme.typography.titleMedium,
                        )
                        if (update.releaseNotes.isNotBlank()) {
                            Text(update.releaseNotes, style = MaterialTheme.typography.bodySmall)
                        }
                        val sizeMb = String.format(Locale.US, "%.1fMB", update.sizeBytes / (1024.0 * 1024.0))
                        if (downloadingUpdate) {
                            Text("다운로드 및 SHA-256 검증 중... $downloadPercent%", style = MaterialTheme.typography.bodySmall)
                            LinearProgressIndicator(
                                progress = { downloadPercent / 100f },
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                        Button(
                            enabled = !downloadingUpdate,
                            onClick = {
                                downloadingUpdate = true
                                downloadPercent = 0
                                statusBanner = "v${update.versionName} 다운로드 시작..."
                                scope.launch {
                                    val res = withContext(Dispatchers.IO) {
                                        appUpdater.downloadAndVerify(appContext, update) { pct ->
                                            downloadPercent = pct
                                        }
                                    }
                                    downloadingUpdate = false
                                    res.onSuccess { apkFile ->
                                        val started = onLaunchInstaller(apkFile)
                                        statusBanner = if (started) {
                                            "설치 창을 열었습니다 — '업데이트'를 눌러 완료하세요!"
                                        } else {
                                            "최초 1회 '이 출처 허용'을 켠 뒤 다시 업데이트 버튼을 눌러주세요."
                                        }
                                    }.onFailure { err ->
                                        statusBanner = "업데이트 실패: ${err.message}"
                                    }
                                }
                            },
                        ) {
                            Text(if (downloadingUpdate) "다운로드 중 ($downloadPercent%)" else "⬇️ 지금 바로 원탭 업데이트 ($sizeMb)")
                        }
                    }
                }
            }

            // 1. Always-On Capture Control Card (AI Silero VAD + M4A compression)
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("1. 상시 녹음 (${captureState.vadEngineName})", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "상태: ${captureState.lastStatusText} · 누적 ${captureState.capturedCount}건 · 대기 큐 ${captureState.pendingWalCount}건",
                        style = MaterialTheme.typography.bodySmall,
                    )

                    if (captureState.isRunning) {
                        val probPct = (captureState.speechProbability.coerceIn(0f, 1f) * 100f).toInt()
                        val stateLabel = when {
                            captureState.isYieldedForCall -> "📞 통화/다른 앱에 마이크 양보 중 (자동 복구 대기)"
                            captureState.isPaused -> "⏸ 일시정지됨"
                            captureState.isSpeaking -> "🎙 사람 목소리 감지됨 ($probPct%)"
                            else -> "👂 주변 소음 무시 중 · 대기 ($probPct%)"
                        }
                        Text(text = stateLabel, style = MaterialTheme.typography.labelLarge)
                        LinearProgressIndicator(
                            progress = { captureState.speechProbability.coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }

                    Text(
                        text = "마이크 수음 모드: ${if (micDirectional) "🎯 지향성 (내 목소리 집중)" else "🌐 무지향성 (주변 대화 포함)"}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (micDirectional) {
                            Button(onClick = {}) { Text("🎯 지향성") }
                            OutlinedButton(
                                onClick = {
                                    micDirectional = false
                                    onMicModeChanged(false)
                                },
                            ) { Text("🌐 무지향성") }
                        } else {
                            OutlinedButton(
                                onClick = {
                                    micDirectional = true
                                    onMicModeChanged(true)
                                },
                            ) { Text("🎯 지향성") }
                            Button(onClick = {}) { Text("🌐 무지향성") }
                        }
                    }

                    Text(
                        text = "AI 목소리 감지 기준 (낮을수록 작은 혼잣말도 잡힘): ${String.format(Locale.US, "%.0f%%", vadThreshold * 100f)}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Slider(
                        value = vadThreshold,
                        onValueChange = {
                            vadThreshold = it
                            onThresholdChanged(it)
                        },
                        valueRange = 0.20f..0.85f,
                    )

                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (!captureState.isRunning) {
                            Button(
                                onClick = {
                                    if (!hasMicPermission()) {
                                        onRequestPermissions()
                                        statusBanner = "마이크 권한을 허용해 주세요."
                                    } else {
                                        onStartCapture()
                                    }
                                },
                            ) {
                                Text("상시 녹음 시작")
                            }
                        } else {
                            Button(onClick = { onTogglePause(captureState.isPaused) }) {
                                Text(if (captureState.isPaused) "재개" else "일시정지")
                            }
                            OutlinedButton(onClick = onForget5m) {
                                Text("최근 5분 삭제")
                            }
                            OutlinedButton(onClick = onStopCapture) {
                                Text("중지")
                            }
                        }
                    }

                    if (!batteryExempt) {
                        OutlinedButton(onClick = onRequestBatteryExemption) {
                            Text("⚡ 배터리 최적화 제외 설정 (화면 꺼짐 유지 필수)")
                        }
                    } else {
                        Text("✅ 배터리 최적화 제외 완료 (백그라운드 유지 보호됨)", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }

            // 2. Tier 2 Proactive AI Briefings (Claude / Claude Duet research & proposals)
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    val prepCount = if (proactiveBriefings.isNotEmpty()) " (${proactiveBriefings.size}건)" else ""
                    Text("2. ✨ AI가 미리 찾아둔 브리핑$prepCount", style = MaterialTheme.typography.titleMedium)
                    Text("맛집 추천·여행·정보 검색 같은 언급은 실행 없이 AI가 먼저 조사해 여기에 정리합니다.", style = MaterialTheme.typography.bodySmall)
                    if (proactiveBriefings.isEmpty()) {
                        Text("아직 조사된 선제적 제안이 없습니다.", style = MaterialTheme.typography.bodySmall)
                    } else {
                        for (item in proactiveBriefings) {
                            val isRunning = runningPrepId == item.handoffId
                            HorizontalDivider()
                            val badge = if (item.deliveryStatus == "completed") "✅ 조사 완료" else "⏳ 조사 대기"
                            Text("$badge · ${item.sourceExcerpt.ifBlank { item.instruction }}", style = MaterialTheme.typography.titleSmall)
                            if (item.resultSummary.isNotBlank()) {
                                Text(item.resultSummary, style = MaterialTheme.typography.bodyMedium)
                            }
                            OutlinedButton(
                                enabled = !isRunning,
                                onClick = {
                                    runningPrepId = item.handoffId
                                    statusBanner = "🔍 Claude가 웹에서 찾아보는 중..."
                                    scope.launch {
                                        val res = withContext(Dispatchers.IO) {
                                            apiClient.runProactivePrep(item.handoffId)
                                        }
                                        runningPrepId = null
                                        res.onSuccess {
                                            statusBanner = "✅ 조사 브리핑 업데이트 완료!"
                                            syncDashboard()
                                        }.onFailure { err ->
                                            statusBanner = "⚠️ 조사 실패: ${err.message}"
                                        }
                                    }
                                },
                            ) {
                                Text(
                                    when {
                                        isRunning -> "🔍 Claude가 조사 중..."
                                        item.resultSummary.isNotBlank() -> "🔄 다시 찾아보기"
                                        else -> "🔍 지금 바로 찾아보기"
                                    },
                                )
                            }
                        }
                    }
                }
            }

            // 3. Tier 3 One-Tap Approval Inbox (placed near the top so pending actions are never missed)
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    val countLabel = if (pendingApprovals.isNotEmpty()) " (${pendingApprovals.size}건 대기)" else ""
                    Text("3. ⚡ 실세계 실행 원탭 승인함$countLabel", style = MaterialTheme.typography.titleMedium)
                    Text("예약·결제·발송 같은 실세계 실행은 여기서 원탭 승인해야 외부 에이전트가 진행합니다.", style = MaterialTheme.typography.bodySmall)
                    if (pendingApprovals.isEmpty()) {
                        Text("현재 승인 대기 중인 실행 요청이 없습니다.", style = MaterialTheme.typography.bodySmall)
                    } else {
                        for (item in pendingApprovals) {
                            HorizontalDivider()
                            Text("[${item.targetAgent}] ${item.instruction}", style = MaterialTheme.typography.bodyMedium)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(
                                    onClick = {
                                        scope.launch {
                                            withContext(Dispatchers.IO) {
                                                apiClient.decideHandoff(item.handoffId, approve = true)
                                            }.onSuccess {
                                                pendingApprovals = pendingApprovals.filterNot { it.handoffId == item.handoffId }
                                                statusBanner = "✅ 승인 완료 — 외부 에이전트 실행 허용됨"
                                            }
                                        }
                                    },
                                ) {
                                    Text("✅ 원탭 승인")
                                }
                                OutlinedButton(
                                    onClick = {
                                        scope.launch {
                                            withContext(Dispatchers.IO) {
                                                apiClient.decideHandoff(item.handoffId, approve = false)
                                            }.onSuccess {
                                                pendingApprovals = pendingApprovals.filterNot { it.handoffId == item.handoffId }
                                                statusBanner = "요청을 거절했습니다."
                                            }
                                        }
                                    },
                                ) {
                                    Text("거절")
                                }
                            }
                        }
                    }
                }
            }

            // 4. Recent Transcripts + Audio Playback + Quick Calibration
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("4. 최근 전사 · 녹음 듣기 · 빠른 교정", style = MaterialTheme.typography.titleMedium)
                    if (recentTranscripts.isEmpty()) {
                        Text("아직 전사된 본인 대화가 없습니다.", style = MaterialTheme.typography.bodySmall)
                    } else {
                        for (item in recentTranscripts) {
                            var edited by remember(item.transcriptId, item.fullText) { mutableStateOf(item.fullText) }
                            val isPlaying = playingChunkId == item.chunkId && item.chunkId.isNotBlank()
                            val isLoadingAudio = loadingAudioChunkId == item.chunkId && item.chunkId.isNotBlank()
                            HorizontalDivider()
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = "${if (item.hasSelfSpeech) "✅ 내 목소리" else "👤 타인/미확인"} · ${item.kind}",
                                    style = MaterialTheme.typography.labelMedium,
                                )
                                if (item.chunkId.isNotBlank()) {
                                    OutlinedButton(
                                        enabled = !isLoadingAudio,
                                        onClick = {
                                            if (isPlaying) {
                                                clipPlayer.stop()
                                                playingChunkId = null
                                            } else {
                                                loadingAudioChunkId = item.chunkId
                                                scope.launch {
                                                    val audioRes = withContext(Dispatchers.IO) {
                                                        apiClient.downloadChunkAudio(appContext.cacheDir, item.chunkId)
                                                    }
                                                    loadingAudioChunkId = null
                                                    audioRes.onSuccess { file ->
                                                        playingChunkId = item.chunkId
                                                        clipPlayer.play(
                                                            file = file,
                                                            chunkId = item.chunkId,
                                                            onCompleted = { playingChunkId = null },
                                                            onError = { msg ->
                                                                playingChunkId = null
                                                                statusBanner = "⚠️ $msg"
                                                            },
                                                        )
                                                    }.onFailure { err ->
                                                        statusBanner = "⚠️ ${err.message}"
                                                    }
                                                }
                                            }
                                        },
                                    ) {
                                        Text(
                                            when {
                                                isLoadingAudio -> "🔊 불러오는 중..."
                                                isPlaying -> "⏹ 정지"
                                                else -> "▶️ 녹음 듣기"
                                            },
                                        )
                                    }
                                }
                            }
                            if (item.scheduleTitles.isNotEmpty()) {
                                Text("📅 일정: ${item.scheduleTitles.joinToString(", ")}", style = MaterialTheme.typography.bodySmall)
                            }
                            if (item.taskTitles.isNotEmpty()) {
                                Text("☑️ 할 일: ${item.taskTitles.joinToString(", ")}", style = MaterialTheme.typography.bodySmall)
                            }
                            OutlinedTextField(
                                value = edited,
                                onValueChange = { edited = it },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                Button(
                                    onClick = {
                                        scope.launch {
                                            withContext(Dispatchers.IO) {
                                                apiClient.calibrateTranscript(
                                                    transcriptId = item.transcriptId,
                                                    correctedText = edited,
                                                    isSelfConfirmed = true,
                                                )
                                            }.onSuccess {
                                                statusBanner = "✅ 음성 메모리 학습 + 내 목소리 누적 반영 완료!"
                                                syncDashboard()
                                            }.onFailure {
                                                statusBanner = "학습 실패: ${it.message}"
                                            }
                                        }
                                    },
                                ) {
                                    Text("교정 학습 + 내 목소리")
                                }
                                OutlinedButton(
                                    onClick = {
                                        scope.launch {
                                            statusBanner = "🧠 학습된 메모리로 재전사 중..."
                                            withContext(Dispatchers.IO) {
                                                apiClient.retranscribeTranscript(item.transcriptId)
                                            }.onSuccess {
                                                statusBanner = "✅ 메모리 반영 재전사 완료!"
                                                syncDashboard()
                                            }.onFailure {
                                                statusBanner = "재전사 실패: ${it.message}"
                                            }
                                        }
                                    },
                                ) {
                                    Text("메모리 재전사")
                                }
                            }
                        }
                    }
                }
            }

            // 5. Adaptive Speech Memory & Week-1 Calibration Summary
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("5. 🎯 내 음성 메모리 (1주일 집중 튜닝)", style = MaterialTheme.typography.titleMedium)
                    val mem = speechMemory
                    if (mem == null) {
                        Text("서버 연결 후 음성 메모리 현황이 표시됩니다.", style = MaterialTheme.typography.bodySmall)
                    } else {
                        Text(
                            "누적 교정 ${mem.totalCorrections}회 · 정답지 ${mem.groundTruthSamples}건 · 내 목소리 누적 ${String.format(Locale.US, "%.1f", mem.selfVoiceSeconds)}초",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        if (mem.terms.isNotEmpty()) {
                            Text("기억 중인 단어: ${mem.terms.joinToString(" · ")}", style = MaterialTheme.typography.bodyMedium)
                        } else {
                            Text("위 전사 카드에서 틀린 단어를 고쳐 저장하면 자동 학습됩니다.", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }

            // 6. Server Connection & Quick Switch Card
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("6. Self-Hosted 서버 연결 설정", style = MaterialTheme.typography.titleMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(
                            onClick = {
                                serverUrl = ServerConfigStore.DEFAULT_SERVER_URL
                                configStore.saveConnection(serverUrl, apiKey)
                                syncDashboard()
                            },
                        ) {
                            Text("Tailscale (외출/5G)")
                        }
                        if (ServerConfigStore.LAN_SERVER_URL != ServerConfigStore.DEFAULT_SERVER_URL) {
                            OutlinedButton(
                                onClick = {
                                    serverUrl = ServerConfigStore.LAN_SERVER_URL
                                    configStore.saveConnection(serverUrl, apiKey)
                                    syncDashboard()
                                },
                            ) {
                                Text("집 Wi-Fi")
                            }
                        }
                    }
                    OutlinedTextField(
                        value = serverUrl,
                        onValueChange = { serverUrl = it },
                        label = { Text("서버 주소") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = apiKey,
                        onValueChange = { apiKey = it },
                        label = { Text("API Key") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true,
                    )
                    Button(
                        onClick = {
                            configStore.saveConnection(serverUrl, apiKey)
                            syncDashboard()
                        },
                    ) {
                        Text("저장 및 연결 확인")
                    }
                }
            }

            // 7. Optional Self-Voice Enrollment Card
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = if (voiceEnrolled) "7. 내 목소리 등록 완료" else "7. 내 목소리 등록 (선택)",
                        style = MaterialTheme.typography.titleMedium,
                    )
                    Text(
                        "이미 등록되어 있으면 다시 할 필요 없으며, 위 3번 카드에서 '교정 학습 + 내 목소리'를 누를 때마다 자동 정교화됩니다.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Button(
                        enabled = !enrolling,
                        onClick = {
                            if (!hasMicPermission()) {
                                onRequestPermissions()
                                statusBanner = "마이크 권한을 허용해 주세요."
                                return@Button
                            }
                            enrolling = true
                            enrollSeconds = 0
                            statusBanner = "30초간 평소 말투로 말씀해 주세요..."
                            scope.launch {
                                val result = runCatching {
                                    val wav = enrollmentRecorder.recordSeconds(30) { sec ->
                                        enrollSeconds = sec
                                    }
                                    withContext(Dispatchers.IO) {
                                        apiClient.enrollSelfVoice(wav).getOrThrow()
                                    }
                                }
                                enrolling = false
                                statusBanner = result.fold(
                                    onSuccess = {
                                        voiceEnrolled = true
                                        configStore.setVoiceEnrolled(true)
                                        "내 목소리 등록이 완료되었습니다!"
                                    },
                                    onFailure = { "목소리 등록 실패: ${it.message}" },
                                )
                            }
                        },
                    ) {
                        Text(if (enrolling) "녹음 중... ($enrollSeconds/30초)" else "내 목소리 30초 재등록")
                    }
                }
            }
        }
    }
}
