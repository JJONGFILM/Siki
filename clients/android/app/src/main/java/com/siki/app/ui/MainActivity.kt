package com.siki.app.ui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color as AndroidColor
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.scale
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.siki.app.BuildConfig
import com.siki.app.audio.AudioClipPlayer
import com.siki.app.audio.VoiceEnrollmentRecorder
import com.siki.app.data.AppReleaseInfo
import com.siki.app.data.AppUpdater
import com.siki.app.data.ServerConfigStore
import com.siki.app.data.SikiApiClient
import com.siki.app.data.SpeechMemorySnapshot
import com.siki.app.data.TranscriptCardItem
import com.siki.app.service.AmbientCaptureService
import com.siki.app.service.CaptureRuntimeState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.util.Locale
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

private enum class SikiTab(val label: String) {
    RECORD("녹음"),
    RECORDS("기록"),
    SETTINGS("설정"),
}

class MainActivity : ComponentActivity() {
    private val pendingDeepLinkUri = mutableStateOf<String?>(null)
    private val cameraGranted = mutableStateOf(false)

    private val permissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions(),
    ) { results ->
        if (results[Manifest.permission.CAMERA] == true) {
            cameraGranted.value = true
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        intent.dataString?.let { pendingDeepLinkUri.value = it }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        intent?.dataString?.let { pendingDeepLinkUri.value = it }
        cameraGranted.value = hasCameraPermission()
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.light(
                AndroidColor.TRANSPARENT,
                AndroidColor.TRANSPARENT,
            ),
            navigationBarStyle = SystemBarStyle.light(
                AndroidColor.WHITE,
                AndroidColor.WHITE,
            ),
        )
        requestInitialPermissions()

        val configStore = ServerConfigStore(applicationContext)
        val apiClient = SikiApiClient(configStore)
        val appUpdater = AppUpdater(configStore)
        val enrollmentRecorder = VoiceEnrollmentRecorder()

        setContent {
            SikiTheme {
                SikiMainApp(
                    configStore = configStore,
                    apiClient = apiClient,
                    appUpdater = appUpdater,
                    enrollmentRecorder = enrollmentRecorder,
                    incomingPairingUri = pendingDeepLinkUri.value,
                    onConsumePairingUri = { pendingDeepLinkUri.value = null },
                    hasMicPermission = { hasMicPermission() },
                    hasCameraPermission = cameraGranted.value || hasCameraPermission(),
                    isIgnoringBatteryOptimizations = { isIgnoringBatteryOptimizations() },
                    onRequestPermissions = { requestInitialPermissions() },
                    onRequestCameraPermission = {
                        permissionLauncher.launch(arrayOf(Manifest.permission.CAMERA))
                    },
                    onRequestBatteryExemption = { requestBatteryOptimizationExemption() },
                    onLaunchInstaller = { apkFile -> appUpdater.launchInstaller(this, apkFile) },
                    onStartCapture = {
                        AmbientCaptureService.sendAction(this, AmbientCaptureService.ACTION_START)
                    },
                    onTogglePause = { isPaused ->
                        val act = if (isPaused) {
                            AmbientCaptureService.ACTION_RESUME
                        } else {
                            AmbientCaptureService.ACTION_PAUSE
                        }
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
                )
            }
        }
    }

    private fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    private fun hasCameraPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) ==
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
private fun SikiMainApp(
    configStore: ServerConfigStore,
    apiClient: SikiApiClient,
    appUpdater: AppUpdater,
    enrollmentRecorder: VoiceEnrollmentRecorder,
    incomingPairingUri: String?,
    onConsumePairingUri: () -> Unit,
    hasMicPermission: () -> Boolean,
    hasCameraPermission: Boolean,
    isIgnoringBatteryOptimizations: () -> Boolean,
    onRequestPermissions: () -> Unit,
    onRequestCameraPermission: () -> Unit,
    onRequestBatteryExemption: () -> Unit,
    onLaunchInstaller: (File) -> Boolean,
    onStartCapture: () -> Unit,
    onTogglePause: (Boolean) -> Unit,
    onThresholdChanged: (Float) -> Unit,
    onMicModeChanged: (Boolean) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val lifecycleOwner = LocalLifecycleOwner.current
    val appContext = LocalContext.current
    val captureState by AmbientCaptureService.state.collectAsState()
    val initial = remember { configStore.load() }

    var activeTab by remember { mutableStateOf(SikiTab.RECORD) }
    var serverUrl by remember { mutableStateOf(initial.serverUrl) }
    var lanUrl by remember { mutableStateOf(initial.lanUrl) }
    var apiKey by remember { mutableStateOf(initial.apiKey) }
    var showQrScanner by remember { mutableStateOf(false) }
    var vadThreshold by remember { mutableFloatStateOf(initial.vadThreshold) }
    var micDirectional by remember { mutableStateOf(initial.micDirectional) }
    var voiceEnrolled by remember { mutableStateOf(initial.selfVoiceEnrolled) }
    var batteryExempt by remember { mutableStateOf(isIgnoringBatteryOptimizations()) }

    var isConnected by remember { mutableStateOf(false) }
    var connectionLabel by remember { mutableStateOf("연결 중") }
    var toastMessage by remember { mutableStateOf<String?>(null) }

    var enrolling by remember { mutableStateOf(false) }
    var enrollSeconds by remember { mutableIntStateOf(0) }
    var recentTranscripts by remember { mutableStateOf<List<TranscriptCardItem>>(emptyList()) }
    var speechMemory by remember { mutableStateOf<SpeechMemorySnapshot?>(null) }
    var availableUpdate by remember { mutableStateOf<AppReleaseInfo?>(null) }
    var downloadingUpdate by remember { mutableStateOf(false) }
    var downloadPercent by remember { mutableIntStateOf(0) }

    val clipPlayer = remember { AudioClipPlayer() }
    var playingChunkId by remember { mutableStateOf<String?>(null) }
    var loadingAudioChunkId by remember { mutableStateOf<String?>(null) }
    var retranscribingId by remember { mutableStateOf<String?>(null) }

    fun showToast(msg: String) {
        toastMessage = msg
    }

    LaunchedEffect(toastMessage) {
        if (toastMessage != null) {
            delay(3_200L)
            toastMessage = null
        }
    }

    fun syncDashboard() {
        scope.launch {
            val health = withContext(Dispatchers.IO) { apiClient.checkHealth() }
            health.onSuccess { json ->
                val enrolled = json.optBoolean("self_voice_enrolled", voiceEnrolled)
                voiceEnrolled = enrolled
                configStore.setVoiceEnrolled(enrolled)
                isConnected = true
                connectionLabel = "연결됨"
            }.onFailure {
                isConnected = false
                connectionLabel = "오프라인"
            }
            withContext(Dispatchers.IO) { appUpdater.checkLatest() }.onSuccess { rel ->
                availableUpdate = if (rel != null && rel.isNewerThanCurrent) rel else null
            }
            withContext(Dispatchers.IO) { apiClient.getSpeechMemory(20) }.onSuccess {
                speechMemory = it
            }
            withContext(Dispatchers.IO) { apiClient.listRecentTranscripts(20) }.onSuccess {
                recentTranscripts = it
            }
        }
    }

    fun toggleAudioPlayback(chunkId: String) {
        if (chunkId.isBlank()) return
        if (playingChunkId == chunkId) {
            clipPlayer.stop()
            playingChunkId = null
            return
        }
        loadingAudioChunkId = chunkId
        scope.launch {
            val audioRes = withContext(Dispatchers.IO) {
                apiClient.downloadChunkAudio(appContext.cacheDir, chunkId)
            }
            loadingAudioChunkId = null
            audioRes.onSuccess { file ->
                playingChunkId = chunkId
                clipPlayer.play(
                    file = file,
                    chunkId = chunkId,
                    onCompleted = { playingChunkId = null },
                    onError = { msg ->
                        playingChunkId = null
                        showToast(msg)
                    },
                )
            }.onFailure { err ->
                showToast(err.message ?: "녹음을 불러오지 못했어요.")
            }
        }
    }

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

    LaunchedEffect(captureState.capturedCount) {
        if (captureState.capturedCount > 0) {
            delay(4_000L)
            syncDashboard()
        }
    }

    Scaffold(
        containerColor = SikiTokens.Canvas,
        bottomBar = {
            SikiBottomNavBar(
                activeTab = activeTab,
                onSelect = { activeTab = it },
            )
        },
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(SikiTokens.Canvas)
                .padding(innerPadding)
                .clipToBounds(),
        ) {
            when (activeTab) {
                SikiTab.RECORD -> RecordHomeTab(
                    captureState = captureState,
                    isConnected = isConnected,
                    connectionLabel = connectionLabel,
                    micDirectional = micDirectional,
                    availableUpdate = availableUpdate,
                    downloadingUpdate = downloadingUpdate,
                    downloadPercent = downloadPercent,
                    latestTranscript = recentTranscripts.firstOrNull(),
                    playingChunkId = playingChunkId,
                    loadingAudioChunkId = loadingAudioChunkId,
                    onRefresh = {
                        syncDashboard()
                        showToast("최신 상태로 새로고침했어요.")
                    },
                    onUpdateNow = { update ->
                        downloadingUpdate = true
                        downloadPercent = 0
                        scope.launch {
                            val res = withContext(Dispatchers.IO) {
                                appUpdater.downloadAndVerify(appContext, update) { pct ->
                                    downloadPercent = pct
                                }
                            }
                            downloadingUpdate = false
                            res.onSuccess { apkFile ->
                                val started = onLaunchInstaller(apkFile)
                                showToast(
                                    if (started) {
                                        "설치 창을 열었어요. '업데이트'를 눌러주세요!"
                                    } else {
                                        "'이 출처 허용'을 켠 뒤 다시 눌러주세요."
                                    },
                                )
                            }.onFailure { err ->
                                showToast("업데이트 실패: ${err.message}")
                            }
                        }
                    },
                    onPrimaryOrbTap = {
                        if (!captureState.isRunning) {
                            if (!hasMicPermission()) {
                                onRequestPermissions()
                                showToast("마이크 권한을 허용해 주세요.")
                            } else {
                                onStartCapture()
                            }
                        } else {
                            onTogglePause(captureState.isPaused)
                        }
                    },
                    onMicModeChanged = { directional ->
                        micDirectional = directional
                        onMicModeChanged(directional)
                        showToast(if (directional) "내 목소리 집중 모드로 바꿨어요." else "주변까지 함께 듣는 모드로 바꿨어요.")
                    },
                    onTogglePlay = { toggleAudioPlayback(it) },
                    onOpenRecords = { activeTab = SikiTab.RECORDS },
                )

                SikiTab.RECORDS -> RecordsTab(
                    transcripts = recentTranscripts,
                    playingChunkId = playingChunkId,
                    loadingAudioChunkId = loadingAudioChunkId,
                    retranscribingId = retranscribingId,
                    onRefresh = {
                        syncDashboard()
                        showToast("기록을 새로 불러왔어요.")
                    },
                    onTogglePlay = { toggleAudioPlayback(it) },
                    onSaveCorrection = { item, editedText ->
                        scope.launch {
                            withContext(Dispatchers.IO) {
                                apiClient.calibrateTranscript(
                                    transcriptId = item.transcriptId,
                                    correctedText = editedText,
                                    isSelfConfirmed = null,
                                )
                            }.onSuccess {
                                showToast("고친 단어를 기억해 뒀어요!")
                                syncDashboard()
                            }.onFailure {
                                showToast("저장에 실패했어요: ${it.message}")
                            }
                        }
                    },
                    onToggleSelfSpeaker = { item, markAsSelf ->
                        scope.launch {
                            withContext(Dispatchers.IO) {
                                apiClient.calibrateTranscript(
                                    transcriptId = item.transcriptId,
                                    correctedText = item.fullText,
                                    isSelfConfirmed = markAsSelf,
                                )
                            }.onSuccess {
                                showToast(
                                    if (markAsSelf) {
                                        "내 목소리로 표시하고 성문에 반영했어요."
                                    } else {
                                        "주변 사람으로 바꾸고, 다음부터 구분하도록 기억했어요."
                                    },
                                )
                                syncDashboard()
                            }.onFailure {
                                showToast("화자 변경 실패: ${it.message}")
                            }
                        }
                    },
                    onRetranscribe = { item ->
                        retranscribingId = item.transcriptId
                        scope.launch {
                            withContext(Dispatchers.IO) {
                                apiClient.retranscribeTranscript(item.transcriptId)
                            }.onSuccess {
                                retranscribingId = null
                                showToast("기억해 둔 단어를 반영해 다시 받아썼어요!")
                                syncDashboard()
                            }.onFailure {
                                retranscribingId = null
                                showToast("다시 받아쓰기 실패: ${it.message}")
                            }
                        }
                    },
                )

                SikiTab.SETTINGS -> SettingsTab(
                    speechMemory = speechMemory,
                    voiceEnrolled = voiceEnrolled,
                    enrolling = enrolling,
                    enrollSeconds = enrollSeconds,
                    vadThreshold = vadThreshold,
                    isConnected = isConnected,
                    batteryExempt = batteryExempt,
                    serverUrl = serverUrl,
                    lanUrl = lanUrl,
                    apiKey = apiKey,
                    onServerUrlChange = { serverUrl = it },
                    onApiKeyChange = { apiKey = it },
                    onOpenQrScanner = { showQrScanner = true },
                    onSaveConnection = { url, key ->
                        serverUrl = url
                        apiKey = key
                        configStore.saveConnection(url, key, lanUrl = lanUrl)
                        syncDashboard()
                        showToast("서버 연결 설정을 저장했어요.")
                    },
                    onThresholdChanged = { next ->
                        vadThreshold = next
                        onThresholdChanged(next)
                    },
                    onRequestBatteryExemption = onRequestBatteryExemption,
                    onStartEnrollment = {
                        if (!hasMicPermission()) {
                            onRequestPermissions()
                            showToast("마이크 권한을 허용해 주세요.")
                            return@SettingsTab
                        }
                        enrolling = true
                        enrollSeconds = 0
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
                            result.onSuccess {
                                voiceEnrolled = true
                                configStore.setVoiceEnrolled(true)
                                showToast("내 목소리 등록을 완료했어요!")
                                syncDashboard()
                            }.onFailure {
                                showToast("목소리 등록 실패: ${it.message}")
                            }
                        }
                    },
                )
            }

            // Subtle floating confirmation pill
            AnimatedVisibility(
                visible = toastMessage != null,
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(horizontal = 20.dp, vertical = 12.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = SikiTokens.Ink,
                    shadowElevation = 6.dp,
                ) {
                    Text(
                        text = toastMessage.orEmpty(),
                        color = Color.White,
                        style = MaterialTheme.typography.labelMedium,
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 10.dp),
                    )
                }
            }
        }
    }

    LaunchedEffect(incomingPairingUri) {
        val raw = incomingPairingUri ?: return@LaunchedEffect
        val parsed = parseSikiPairingUri(raw)
        if (parsed != null) {
            serverUrl = parsed.serverUrl
            lanUrl = parsed.lanUrl
            if (parsed.apiKey.isNotBlank()) apiKey = parsed.apiKey
            configStore.saveConnection(serverUrl, apiKey, lanUrl = lanUrl)
            syncDashboard()
            showToast("PC Siki 서버와 바로 연결됐어요!")
        }
        onConsumePairingUri()
    }

    if (showQrScanner) {
        QrPairingScannerDialog(
            hasCameraPermission = hasCameraPermission,
            onRequestCameraPermission = onRequestCameraPermission,
            onPaired = { parsed ->
                serverUrl = parsed.serverUrl
                lanUrl = parsed.lanUrl
                if (parsed.apiKey.isNotBlank()) apiKey = parsed.apiKey
                configStore.saveConnection(serverUrl, apiKey, lanUrl = lanUrl)
                showQrScanner = false
                syncDashboard()
                showToast("QR 코드로 PC Siki 서버에 연결됐어요!")
            },
            onDismiss = { showQrScanner = false },
        )
    }
}

// ============================================================================
// SCREEN 1 — 녹음 (Acoustic Paper Minimal Home Tab)
// ============================================================================
@Composable
private fun RecordHomeTab(
    captureState: CaptureRuntimeState,
    isConnected: Boolean,
    connectionLabel: String,
    micDirectional: Boolean,
    availableUpdate: AppReleaseInfo?,
    downloadingUpdate: Boolean,
    downloadPercent: Int,
    latestTranscript: TranscriptCardItem?,
    playingChunkId: String?,
    loadingAudioChunkId: String?,
    onRefresh: () -> Unit,
    onUpdateNow: (AppReleaseInfo) -> Unit,
    onPrimaryOrbTap: () -> Unit,
    onMicModeChanged: (Boolean) -> Unit,
    onTogglePlay: (String) -> Unit,
    onOpenRecords: () -> Unit,
) {
    val isActiveListening = captureState.isRunning && !captureState.isPaused && !captureState.isYieldedForCall
    val speechProb = captureState.speechProbability.coerceIn(0f, 1f)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp, vertical = 10.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        // Top Bar: Siki acoustic mark + wordmark + live dot | Sage status pill + refresh button
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 4.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                SikiBrandMarkIcon(size = 26.dp)
                Text(
                    text = "Siki",
                    fontSize = 20.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = (-0.5).sp,
                    color = SikiTokens.Ink,
                )
                Box(
                    modifier = Modifier
                        .size(7.dp)
                        .clip(CircleShape)
                        .background(if (isActiveListening) SikiTokens.Accent else SikiTokens.InkFaded),
                )
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = if (isConnected) SikiTokens.SageBg else SikiTokens.WarningBg,
                    border = BorderStroke(
                        1.dp,
                        if (isConnected) SikiTokens.SageBorder else SikiTokens.WarningBorder,
                    ),
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(6.dp)
                                .clip(CircleShape)
                                .background(if (isConnected) SikiTokens.Sage else SikiTokens.Warning),
                        )
                        Text(
                            text = connectionLabel,
                            fontSize = 11.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = if (isConnected) SikiTokens.Sage else SikiTokens.Warning,
                        )
                    }
                }

                Surface(
                    onClick = onRefresh,
                    shape = CircleShape,
                    color = SikiTokens.Surface,
                    border = BorderStroke(1.dp, SikiTokens.Border),
                    modifier = Modifier.size(34.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        SikiRefreshIcon(color = SikiTokens.InkSecondary, size = 16.dp)
                    }
                }
            }
        }

        // Slim OTA update pill (only shown when a newer APK is published)
        if (availableUpdate != null) {
            Spacer(modifier = Modifier.height(6.dp))
            Surface(
                onClick = { if (!downloadingUpdate) onUpdateNow(availableUpdate) },
                shape = RoundedCornerShape(999.dp),
                color = SikiTokens.Surface,
                border = BorderStroke(1.dp, SikiTokens.BorderStrong),
                shadowElevation = 1.dp,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(7.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(6.dp)
                            .clip(CircleShape)
                            .background(SikiTokens.Accent),
                    )
                    Text(
                        text = if (downloadingUpdate) {
                            "v${availableUpdate.versionName} 내려받는 중... $downloadPercent%"
                        } else {
                            "새 버전 v${availableUpdate.versionName} 업데이트"
                        },
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Medium,
                        color = SikiTokens.Ink,
                    )
                }
            }
        }

        Spacer(modifier = Modifier.weight(1f))

        // Center Hero: 12-Tick Precision Acoustic Dial Orb (tap to pause / resume / start)
        AcousticPrecisionOrb(
            isActiveListening = isActiveListening,
            speechProbability = speechProb,
            onClick = onPrimaryOrbTap,
        )

        Spacer(modifier = Modifier.height(18.dp))

        val primaryStatus = when {
            !captureState.isRunning -> "눌러서 상시 녹음 시작"
            captureState.isYieldedForCall -> "통화 중 잠시 양보"
            captureState.isPaused -> "일시정지됨"
            captureState.isSpeaking -> "말소리 듣는 중"
            else -> "조용히 듣고 있어요"
        }
        val countCopy = when {
            !captureState.isRunning -> "말할 때만 자동으로 저장돼요"
            captureState.isYieldedForCall -> "통화가 끝나면 자동으로 다시 켜져요"
            captureState.isPaused -> "가운데 버튼을 누르면 다시 들어요"
            captureState.pendingWalCount > 0 -> "전송 대기 ${captureState.pendingWalCount}건 · 오늘 ${captureState.capturedCount}건"
            else -> "오늘 ${captureState.capturedCount}건 기록됨"
        }
        val statusPillLabel = when {
            !captureState.isRunning -> null
            captureState.isPaused -> "일시정지"
            captureState.isSpeaking -> "목소리 감지"
            else -> "듣는 중"
        }

        Text(
            text = primaryStatus,
            style = MaterialTheme.typography.titleLarge,
            color = SikiTokens.Ink,
        )
        Spacer(modifier = Modifier.height(6.dp))
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(7.dp),
        ) {
            Text(
                text = countCopy,
                fontSize = 13.sp,
                fontWeight = FontWeight.Medium,
                color = SikiTokens.InkSecondary,
            )
            if (statusPillLabel != null) {
                Surface(
                    shape = RoundedCornerShape(999.dp),
                    color = if (isActiveListening) SikiTokens.AccentSoft else SikiTokens.SurfaceSubtle,
                    border = BorderStroke(
                        1.dp,
                        if (isActiveListening) SikiTokens.AccentHalo else SikiTokens.Border,
                    ),
                ) {
                    Text(
                        text = statusPillLabel,
                        fontSize = 10.5.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = if (isActiveListening) SikiTokens.Accent else SikiTokens.InkMuted,
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                    )
                }
            }
        }

        Spacer(modifier = Modifier.weight(1f))

        // Mic mode segmented switch: 내 목소리 집중 vs 주변까지 함께
        Surface(
            shape = RoundedCornerShape(14.dp),
            color = SikiTokens.SurfaceStone,
            border = BorderStroke(1.dp, SikiTokens.Border),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(3.dp),
            ) {
                SegmentedOption(
                    label = "내 목소리 집중",
                    selected = micDirectional,
                    isDirectional = true,
                    modifier = Modifier.weight(1f),
                    onClick = { if (!micDirectional) onMicModeChanged(true) },
                )
                SegmentedOption(
                    label = "주변까지 함께",
                    selected = !micDirectional,
                    isDirectional = false,
                    modifier = Modifier.weight(1f),
                    onClick = { if (micDirectional) onMicModeChanged(false) },
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // Clean Bottom Peek Card: 방금 잡힌 말 (no left accent stripe)
        Surface(
            onClick = onOpenRecords,
            shape = RoundedCornerShape(16.dp),
            color = SikiTokens.Surface,
            border = BorderStroke(1.dp, SikiTokens.Border),
            shadowElevation = 1.dp,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 15.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = "방금 잡힌 말",
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = SikiTokens.Accent,
                        )
                        if (latestTranscript != null) {
                            val ts = formatKoreanTimestamp(latestTranscript.createdAt)
                            if (ts.isNotBlank()) {
                                Text("·", fontSize = 11.sp, color = SikiTokens.InkFaded)
                                Text(
                                    text = ts,
                                    fontSize = 11.sp,
                                    color = SikiTokens.InkMuted,
                                )
                            }
                        }
                    }

                    if (latestTranscript != null && latestTranscript.chunkId.isNotBlank()) {
                        PlayClipPill(
                            isPlaying = playingChunkId == latestTranscript.chunkId,
                            isLoading = loadingAudioChunkId == latestTranscript.chunkId,
                            onClick = { onTogglePlay(latestTranscript.chunkId) },
                        )
                    }
                }

                if (latestTranscript == null) {
                    Text(
                        text = "아직 잡힌 말이 없어요. 평소처럼 말씀하시면 여기에 바로 나타납니다.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = SikiTokens.InkMuted,
                    )
                } else {
                    val peekLines = remember(latestTranscript.transcriptId, latestTranscript.segments) {
                        buildDialogueLines(latestTranscript.segments)
                    }
                    if (peekLines.isNotEmpty()) {
                        Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            for (line in peekLines.take(2)) {
                                DialogueTurnRow(line = line, maxLines = 1)
                            }
                        }
                    } else {
                        Text(
                            text = latestTranscript.fullText,
                            fontSize = 14.sp,
                            lineHeight = 20.sp,
                            color = SikiTokens.Ink,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(6.dp))
    }
}

@Composable
private fun AcousticPrecisionOrb(
    isActiveListening: Boolean,
    speechProbability: Float,
    onClick: () -> Unit,
) {
    val infinite = rememberInfiniteTransition(label = "acousticDial")
    val pulse by infinite.animateFloat(
        initialValue = 0.96f,
        targetValue = 1.04f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 2400, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse,
        ),
        label = "dialPulse",
    )

    val speechBoost by animateFloatAsState(
        targetValue = if (isActiveListening) speechProbability * 0.10f else 0f,
        animationSpec = tween(140),
        label = "speechBoost",
    )

    val coreTop by animateColorAsState(
        targetValue = if (isActiveListening) SikiTokens.AccentLight else SikiTokens.PausedRim,
        animationSpec = tween(240),
        label = "coreTop",
    )
    val coreBottom by animateColorAsState(
        targetValue = if (isActiveListening) SikiTokens.AccentRim else SikiTokens.PausedCore,
        animationSpec = tween(240),
        label = "coreBottom",
    )

    Box(
        modifier = Modifier.size(204.dp),
        contentAlignment = Alignment.Center,
    ) {
        // 12-Tick Precision Analog Dial + Symmetric Active Arcs
        Canvas(modifier = Modifier.fillMaxSize()) {
            val center = Offset(size.width / 2f, size.height / 2f)
            val outerR = size.minDimension * 0.47f
            val innerR = size.minDimension * 0.385f

            // Subtle outer dial hairline
            drawCircle(
                color = SikiTokens.Border,
                radius = outerR,
                center = center,
                style = Stroke(width = 1.dp.toPx()),
            )
            // Inner concentric reference ring
            drawCircle(
                color = SikiTokens.BorderStrong.copy(alpha = 0.55f),
                radius = innerR,
                center = center,
                style = Stroke(width = 1.dp.toPx()),
            )

            // 12 radial precision tick marks
            for (i in 0 until 12) {
                val angleRad = (i * 30.0 - 90.0) * PI / 180.0
                val isCardinal = i % 3 == 0
                val tickLen = if (isCardinal) 8.dp.toPx() else 5.dp.toPx()
                val startR = outerR
                val endR = outerR - tickLen
                drawLine(
                    color = if (isCardinal) SikiTokens.InkFaded else SikiTokens.BorderStrong,
                    start = Offset(
                        center.x + (startR * cos(angleRad)).toFloat(),
                        center.y + (startR * sin(angleRad)).toFloat(),
                    ),
                    end = Offset(
                        center.x + (endR * cos(angleRad)).toFloat(),
                        center.y + (endR * sin(angleRad)).toFloat(),
                    ),
                    strokeWidth = if (isCardinal) 1.5.dp.toPx() else 1.dp.toPx(),
                    cap = StrokeCap.Round,
                )
            }

            // Symmetric Vermilion precision arcs when actively listening
            if (isActiveListening) {
                val arcR = outerR - 5.dp.toPx()
                val arcRect = Size(arcR * 2f, arcR * 2f)
                val arcTopLeft = Offset(center.x - arcR, center.y - arcR)
                val arcStroke = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round)
                drawArc(
                    color = SikiTokens.Accent.copy(alpha = 0.85f),
                    startAngle = -90f,
                    sweepAngle = 58f + speechProbability * 18f,
                    useCenter = false,
                    topLeft = arcTopLeft,
                    size = arcRect,
                    style = arcStroke,
                )
                drawArc(
                    color = SikiTokens.Accent.copy(alpha = 0.85f),
                    startAngle = 90f,
                    sweepAngle = 58f + speechProbability * 18f,
                    useCenter = false,
                    topLeft = arcTopLeft,
                    size = arcRect,
                    style = arcStroke,
                )
            }
        }

        // Soft warm breathing halo behind core
        if (isActiveListening) {
            Box(
                modifier = Modifier
                    .size(144.dp)
                    .scale(pulse + speechBoost)
                    .clip(CircleShape)
                    .background(SikiTokens.AccentHaloOuter),
            )
        }

        // Tactile 3D Vermilion / Sumi Ink Core Button
        Box(
            modifier = Modifier
                .size(120.dp)
                .shadow(
                    elevation = if (isActiveListening) 14.dp else 8.dp,
                    shape = CircleShape,
                    ambientColor = coreBottom,
                    spotColor = coreBottom,
                )
                .clip(CircleShape)
                .background(
                    Brush.radialGradient(
                        colors = listOf(coreTop, coreBottom),
                        center = Offset(110f, 80f),
                        radius = 260f,
                    ),
                )
                .border(
                    width = 1.5.dp,
                    color = Color.White.copy(alpha = 0.22f),
                    shape = CircleShape,
                )
                .clickable(onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            SikiMicIcon(color = Color.White, size = 38.dp)
        }
    }
}

@Composable
private fun SegmentedOption(
    label: String,
    selected: Boolean,
    isDirectional: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(11.dp),
        color = if (selected) SikiTokens.Surface else Color.Transparent,
        shadowElevation = if (selected) 1.dp else 0.dp,
        modifier = modifier.height(38.dp),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp, Alignment.CenterHorizontally),
        ) {
            val iconTint = if (selected) SikiTokens.Ink else SikiTokens.InkMuted
            if (isDirectional) {
                SikiPersonIcon(color = iconTint, size = 14.dp)
            } else {
                SikiPeopleIcon(color = iconTint, size = 15.dp)
            }
            Text(
                text = label,
                fontSize = 12.5.sp,
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                color = if (selected) SikiTokens.Ink else SikiTokens.InkSecondary,
            )
        }
    }
}

@Composable
private fun PlayClipPill(
    isPlaying: Boolean,
    isLoading: Boolean,
    onClick: () -> Unit,
) {
    Box(
        modifier = Modifier
            .size(24.dp)
            .clip(CircleShape)
            .background(if (isPlaying) SikiTokens.AccentSoft else SikiTokens.SurfaceSubtle)
            .border(
                width = 1.dp,
                color = if (isPlaying) SikiTokens.AccentHalo else SikiTokens.Border,
                shape = CircleShape,
            )
            .clickable(enabled = !isLoading, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        when {
            isLoading -> Box(
                modifier = Modifier
                    .size(6.dp)
                    .clip(CircleShape)
                    .background(SikiTokens.InkMuted),
            )
            isPlaying -> SikiStopIcon(color = SikiTokens.Accent, size = 10.dp)
            else -> SikiPlayIcon(color = SikiTokens.InkSecondary, size = 11.dp)
        }
    }
}

// ============================================================================
// SCREEN 2 — 기록 (Transcripts & Easy Inline Correction Tab)
// ============================================================================
@Composable
private fun RecordsTab(
    transcripts: List<TranscriptCardItem>,
    playingChunkId: String?,
    loadingAudioChunkId: String?,
    retranscribingId: String?,
    onRefresh: () -> Unit,
    onTogglePlay: (String) -> Unit,
    onSaveCorrection: (TranscriptCardItem, String) -> Unit,
    onToggleSelfSpeaker: (TranscriptCardItem, Boolean) -> Unit,
    onRetranscribe: (TranscriptCardItem) -> Unit,
) {
    var editingId by remember { mutableStateOf<String?>(null) }
    var activeFilter by remember { mutableStateOf(RecordFilter.ALL) }
    val filtered = remember(transcripts, activeFilter) {
        transcripts.filter {
            matchesRecordFilter(
                filter = activeFilter,
                hasSelfSpeech = it.hasSelfSpeech,
                hasSchedules = it.scheduleTitles.isNotEmpty(),
            )
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text("기록", style = MaterialTheme.typography.headlineMedium)
                Text(
                    "틀린 글자를 고치면 다음부터 더 정확해져요",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            Surface(
                onClick = onRefresh,
                shape = CircleShape,
                color = SikiTokens.Surface,
                border = BorderStroke(1.dp, SikiTokens.Border),
                modifier = Modifier.size(34.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    SikiRefreshIcon(color = SikiTokens.InkSecondary, size = 16.dp)
                }
            }
        }

        // Neon filter bar: count on left + interactive pills on right
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "최근 · ${filtered.size}건",
                fontSize = 12.sp,
                fontWeight = FontWeight.Medium,
                color = SikiTokens.InkSecondary,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                for (filter in RecordFilter.entries) {
                    val selected = filter == activeFilter
                    Surface(
                        onClick = { activeFilter = filter },
                        shape = RoundedCornerShape(999.dp),
                        color = if (selected) SikiTokens.Ink else SikiTokens.SurfaceSubtle,
                        border = BorderStroke(
                            1.dp,
                            if (selected) SikiTokens.Ink else SikiTokens.Border,
                        ),
                    ) {
                        Text(
                            text = filter.label,
                            fontSize = 11.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            color = if (selected) Color.White else SikiTokens.InkSecondary,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
                        )
                    }
                }
            }
        }

        if (filtered.isEmpty()) {
            Surface(
                shape = RoundedCornerShape(16.dp),
                color = SikiTokens.Surface,
                border = BorderStroke(1.dp, SikiTokens.Border),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(
                    modifier = Modifier.padding(22.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(5.dp),
                ) {
                    Text(
                        text = if (transcripts.isEmpty()) "아직 기록된 말이 없어요" else "해당 조건의 기록이 없어요",
                        style = MaterialTheme.typography.titleMedium,
                    )
                    Text(
                        text = if (transcripts.isEmpty()) {
                            "녹음 탭에서 상시 녹음을 켜두면 내 말들이 여기에 차곡차곡 정리돼요."
                        } else {
                            "다른 필터를 선택하면 전체 기록을 볼 수 있어요."
                        },
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        } else {
            for (item in filtered) {
                val isEditing = editingId == item.transcriptId
                val isRetranscribing = retranscribingId == item.transcriptId
                var draftText by remember(item.transcriptId, item.fullText, isEditing) {
                    mutableStateOf(item.fullText)
                }

                Surface(
                    shape = RoundedCornerShape(16.dp),
                    color = SikiTokens.Surface,
                    border = BorderStroke(
                        if (isEditing) 1.5.dp else 1.dp,
                        if (isEditing) SikiTokens.Accent else SikiTokens.Border,
                    ),
                    shadowElevation = 1.dp,
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(
                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        // Compact metadata row: colored dot + speaker/kind + time + Play button
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(6.dp)
                                        .clip(CircleShape)
                                        .background(if (item.hasSelfSpeech) SikiTokens.Accent else SikiTokens.Slate),
                                )
                                Text(
                                    text = "${if (item.hasSelfSpeech) "내 목소리" else "주변 사람"} · ${formatKindKorean(item.kind)}",
                                    fontSize = 11.5.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    color = SikiTokens.Ink,
                                )
                                val timeText = formatKoreanTimestamp(item.createdAt)
                                if (timeText.isNotBlank()) {
                                    Text("·", fontSize = 11.sp, color = SikiTokens.InkFaded)
                                    Text(
                                        text = timeText,
                                        fontSize = 11.sp,
                                        color = SikiTokens.InkMuted,
                                    )
                                }
                            }

                            if (item.chunkId.isNotBlank()) {
                                PlayClipPill(
                                    isPlaying = playingChunkId == item.chunkId,
                                    isLoading = loadingAudioChunkId == item.chunkId,
                                    onClick = { onTogglePlay(item.chunkId) },
                                )
                            }
                        }

                        // Transcript body (clean text by default; Vermilion-focused inline edit when editing)
                        if (isEditing) {
                            OutlinedTextField(
                                value = draftText,
                                onValueChange = { draftText = it },
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(10.dp),
                                colors = OutlinedTextFieldDefaults.colors(
                                    focusedBorderColor = SikiTokens.BorderStrong,
                                    unfocusedBorderColor = SikiTokens.Border,
                                    focusedContainerColor = SikiTokens.Canvas,
                                    unfocusedContainerColor = SikiTokens.Canvas,
                                ),
                                textStyle = MaterialTheme.typography.bodyLarge,
                            )
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Button(
                                    onClick = {
                                        onSaveCorrection(item, draftText)
                                        editingId = null
                                    },
                                    shape = RoundedCornerShape(999.dp),
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = SikiTokens.Ink,
                                        contentColor = Color.White,
                                    ),
                                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 7.dp),
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                                    ) {
                                        SikiCheckIcon(color = Color.White, size = 13.dp)
                                        Text("고쳐서 기억시키기", fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
                                    }
                                }
                                Surface(
                                    onClick = { editingId = null },
                                    shape = RoundedCornerShape(999.dp),
                                    color = SikiTokens.SurfaceSubtle,
                                    border = BorderStroke(1.dp, SikiTokens.Border),
                                ) {
                                    Text(
                                        text = "취소",
                                        fontSize = 12.sp,
                                        fontWeight = FontWeight.Medium,
                                        color = SikiTokens.InkSecondary,
                                        modifier = Modifier.padding(horizontal = 13.dp, vertical = 8.dp),
                                    )
                                }
                            }
                        } else {
                            val dialogueLines = remember(item.transcriptId, item.segments) {
                                buildDialogueLines(item.segments)
                            }
                            if (dialogueLines.isNotEmpty()) {
                                Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                    for (line in dialogueLines) {
                                        DialogueTurnRow(line = line)
                                    }
                                }
                            } else {
                                Text(
                                    text = item.fullText.ifBlank { "(비어 있는 기록)" },
                                    fontSize = 14.5.sp,
                                    lineHeight = 20.sp,
                                    color = SikiTokens.Ink,
                                )
                            }

                            if (item.scheduleTitles.isNotEmpty()) {
                                Surface(
                                    shape = RoundedCornerShape(7.dp),
                                    color = SikiTokens.SlateBg,
                                    border = BorderStroke(1.dp, SikiTokens.SlateBorder),
                                ) {
                                    Text(
                                        text = "일정 · ${item.scheduleTitles.joinToString(", ")}",
                                        fontSize = 11.5.sp,
                                        color = SikiTokens.Slate,
                                        fontWeight = FontWeight.Medium,
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                                    )
                                }
                            }

                            HorizontalDivider(color = SikiTokens.SurfaceSubtle, thickness = 1.dp)

                            Row(
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Row(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(6.dp))
                                        .clickable { editingId = item.transcriptId }
                                        .padding(horizontal = 2.dp, vertical = 1.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    SikiEditIcon(color = SikiTokens.InkMuted, size = 12.dp)
                                    Text(
                                        text = "고치기",
                                        fontSize = 11.5.sp,
                                        fontWeight = FontWeight.Medium,
                                        color = SikiTokens.InkMuted,
                                    )
                                }
                                Text("·", color = SikiTokens.InkFaded, fontSize = 11.sp)
                                Row(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(6.dp))
                                        .clickable(enabled = !isRetranscribing) { onRetranscribe(item) }
                                        .padding(horizontal = 2.dp, vertical = 1.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    SikiRefreshIcon(
                                        color = if (isRetranscribing) SikiTokens.InkFaded else SikiTokens.InkMuted,
                                        size = 12.dp,
                                    )
                                    Text(
                                        text = if (isRetranscribing) "다시 받아쓰는 중..." else "다시 받아쓰기",
                                        fontSize = 11.5.sp,
                                        fontWeight = FontWeight.Medium,
                                        color = if (isRetranscribing) SikiTokens.InkFaded else SikiTokens.InkMuted,
                                    )
                                }
                                Text("·", color = SikiTokens.InkFaded, fontSize = 11.sp)
                                Text(
                                    text = if (item.hasSelfSpeech) "내 목소리 아님" else "내 목소리 맞음",
                                    fontSize = 11.5.sp,
                                    fontWeight = FontWeight.Medium,
                                    color = if (item.hasSelfSpeech) SikiTokens.InkMuted else SikiTokens.Slate,
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(6.dp))
                                        .clickable { onToggleSelfSpeaker(item, !item.hasSelfSpeech) }
                                        .padding(horizontal = 2.dp, vertical = 1.dp),
                                )
                            }
                        }
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(10.dp))
    }
}

@Composable
private fun DialogueTurnRow(
    line: DialogueLine,
    maxLines: Int = Int.MAX_VALUE,
) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Surface(
            shape = RoundedCornerShape(6.dp),
            color = if (line.isSelf) SikiTokens.AccentSoft else SikiTokens.SlateBg,
            border = BorderStroke(
                1.dp,
                if (line.isSelf) SikiTokens.AccentHalo else SikiTokens.SlateBorder,
            ),
            modifier = Modifier
                .padding(top = 1.dp)
                .widthIn(min = 44.dp),
        ) {
            Box(
                contentAlignment = Alignment.Center,
                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
            ) {
                Text(
                    text = line.speakerLabel,
                    fontSize = 10.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = if (line.isSelf) SikiTokens.Accent else SikiTokens.Slate,
                )
            }
        }
        Text(
            text = line.text,
            fontSize = 14.sp,
            lineHeight = 19.5.sp,
            color = SikiTokens.Ink,
            maxLines = maxLines,
            overflow = if (maxLines == Int.MAX_VALUE) TextOverflow.Clip else TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
    }
}

// ============================================================================
// SCREEN 3 — 설정 (Acoustic Paper Voice Memory & Tuning)
// ============================================================================
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun SettingsTab(
    speechMemory: SpeechMemorySnapshot?,
    voiceEnrolled: Boolean,
    enrolling: Boolean,
    enrollSeconds: Int,
    vadThreshold: Float,
    isConnected: Boolean,
    batteryExempt: Boolean,
    serverUrl: String,
    lanUrl: String,
    apiKey: String,
    onServerUrlChange: (String) -> Unit,
    onApiKeyChange: (String) -> Unit,
    onOpenQrScanner: () -> Unit,
    onSaveConnection: (String, String) -> Unit,
    onThresholdChanged: (Float) -> Unit,
    onRequestBatteryExemption: () -> Unit,
    onStartEnrollment: () -> Unit,
) {
    var advancedExpanded by remember { mutableStateOf(false) }
    val activePreset = nearestSensitivityPreset(vadThreshold)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text("설정", style = MaterialTheme.typography.headlineMedium)
            Surface(
                shape = RoundedCornerShape(999.dp),
                color = SikiTokens.SurfaceSubtle,
                border = BorderStroke(1.dp, SikiTokens.Border),
            ) {
                Text(
                    text = "v${BuildConfig.VERSION_NAME}",
                    fontSize = 11.5.sp,
                    fontWeight = FontWeight.Medium,
                    color = SikiTokens.InkSecondary,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                )
            }
        }

        // Section 1: 내가 가르친 단어
        Surface(
            shape = RoundedCornerShape(16.dp),
            color = SikiTokens.Surface,
            border = BorderStroke(1.dp, SikiTokens.Border),
            shadowElevation = 1.dp,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 15.dp, vertical = 13.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    SikiSparkIcon(color = SikiTokens.Accent, size = 15.dp)
                    Text("내가 가르친 단어", style = MaterialTheme.typography.titleMedium)
                }
                if (speechMemory == null) {
                    Text("서버와 연결되면 기억 중인 단어가 표시돼요.", style = MaterialTheme.typography.bodySmall)
                } else {
                    Text(
                        text = "교정 ${speechMemory.totalCorrections}회 · 내 목소리 ${String.format(Locale.US, "%.0f", speechMemory.selfVoiceSeconds)}초 학습",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    if (speechMemory.terms.isNotEmpty()) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            for (term in speechMemory.terms) {
                                Surface(
                                    shape = RoundedCornerShape(999.dp),
                                    color = SikiTokens.Canvas,
                                    border = BorderStroke(1.dp, SikiTokens.Border),
                                ) {
                                    Row(
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(5.dp),
                                    ) {
                                        Box(
                                            modifier = Modifier
                                                .size(4.5.dp)
                                                .clip(CircleShape)
                                                .background(SikiTokens.Accent),
                                        )
                                        Text(
                                            text = term,
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.Medium,
                                            color = SikiTokens.Ink,
                                        )
                                    }
                                }
                            }
                        }
                    } else {
                        Text(
                            text = "기록 탭에서 틀린 글자를 고쳐 저장하면 자동으로 여기 쌓여요.",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }

        // Section 2: 내 목소리 (with Neon mini voiceprint waveform)
        Surface(
            shape = RoundedCornerShape(16.dp),
            color = SikiTokens.Surface,
            border = BorderStroke(1.dp, SikiTokens.Border),
            shadowElevation = 1.dp,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 15.dp, vertical = 13.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            SikiPersonIcon(color = SikiTokens.Sage, size = 15.dp)
                            Text("내 목소리", style = MaterialTheme.typography.titleMedium)
                        }
                        Text(
                            text = "내 말과 TV·주변 사람 소리를 구분해요",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = if (voiceEnrolled) SikiTokens.SageBg else SikiTokens.WarningBg,
                        border = BorderStroke(
                            1.dp,
                            if (voiceEnrolled) SikiTokens.SageBorder else SikiTokens.WarningBorder,
                        ),
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            if (voiceEnrolled) {
                                SikiCheckIcon(color = SikiTokens.Sage, size = 11.dp)
                            }
                            Text(
                                text = if (voiceEnrolled) "등록 완료" else "미등록",
                                fontSize = 11.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = if (voiceEnrolled) SikiTokens.Sage else SikiTokens.Warning,
                            )
                        }
                    }
                }

                if (enrolling) {
                    LinearProgressIndicator(
                        progress = { (enrollSeconds / 30f).coerceIn(0f, 1f) },
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(6.dp)
                            .clip(RoundedCornerShape(999.dp)),
                        color = SikiTokens.Accent,
                        trackColor = SikiTokens.SurfaceStone,
                    )
                    Text(
                        text = "평소 말투로 편하게 말씀해 주세요 ($enrollSeconds / 30초)",
                        fontSize = 12.sp,
                        color = SikiTokens.Accent,
                        fontWeight = FontWeight.Medium,
                    )
                }

                // Recessed voiceprint waveform strip + action button
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = SikiTokens.Canvas,
                    border = BorderStroke(1.dp, SikiTokens.Border),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 8.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            VoiceprintMiniWaveform(enrolled = voiceEnrolled)
                            Text(
                                text = if (voiceEnrolled) "내 음색 프로필" else "등록 필요",
                                fontSize = 11.5.sp,
                                color = SikiTokens.InkMuted,
                            )
                        }

                        Surface(
                            onClick = { if (!enrolling) onStartEnrollment() },
                            shape = RoundedCornerShape(999.dp),
                            color = SikiTokens.Surface,
                            border = BorderStroke(1.dp, SikiTokens.BorderStrong),
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 11.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                SikiMicIcon(color = SikiTokens.Ink, size = 12.dp)
                                Text(
                                    text = when {
                                        enrolling -> "${enrollSeconds}초..."
                                        voiceEnrolled -> "30초 다시 등록"
                                        else -> "30초 등록"
                                    },
                                    fontSize = 11.5.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    color = SikiTokens.Ink,
                                )
                            }
                        }
                    }
                }
            }
        }

        // Section 3: 마이크 감도 (Neon Vermilion readout + 3 presets + tick-scale slider)
        Surface(
            shape = RoundedCornerShape(16.dp),
            color = SikiTokens.Surface,
            border = BorderStroke(1.dp, SikiTokens.Border),
            shadowElevation = 1.dp,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(
                modifier = Modifier.padding(horizontal = 15.dp, vertical = 13.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        SikiWaveIcon(color = SikiTokens.InkSecondary, size = 15.dp)
                        Text("마이크 감도", style = MaterialTheme.typography.titleMedium)
                    }
                    Text(
                        text = "${String.format(Locale.US, "%.0f%%", vadThreshold * 100f)}",
                        fontSize = 14.sp,
                        fontWeight = FontWeight.Bold,
                        color = SikiTokens.Accent,
                    )
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    for (preset in SensitivityPreset.entries) {
                        val isSelected = activePreset == preset && abs(vadThreshold - preset.threshold) < 0.11f
                        Surface(
                            onClick = { onThresholdChanged(preset.threshold) },
                            shape = RoundedCornerShape(10.dp),
                            color = if (isSelected) SikiTokens.Ink else SikiTokens.SurfaceSubtle,
                            border = BorderStroke(
                                1.dp,
                                if (isSelected) SikiTokens.Ink else SikiTokens.Border,
                            ),
                            modifier = Modifier.weight(1f),
                        ) {
                            Box(
                                contentAlignment = Alignment.Center,
                                modifier = Modifier.padding(vertical = 8.dp, horizontal = 4.dp),
                            ) {
                                Text(
                                    text = preset.label,
                                    fontSize = 12.sp,
                                    fontWeight = if (isSelected) FontWeight.SemiBold else FontWeight.Medium,
                                    color = if (isSelected) Color.White else SikiTokens.InkSecondary,
                                    maxLines = 1,
                                )
                            }
                        }
                    }
                }

                Text(
                    text = activePreset.caption,
                    style = MaterialTheme.typography.bodySmall,
                )

                Slider(
                    value = vadThreshold,
                    onValueChange = onThresholdChanged,
                    valueRange = 0.20f..0.80f,
                    colors = SliderDefaults.colors(
                        thumbColor = SikiTokens.Accent,
                        activeTrackColor = SikiTokens.Accent,
                        inactiveTrackColor = SikiTokens.BorderStrong,
                    ),
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    for (tick in listOf("20%", "35%", "50%", "65%", "80%")) {
                        Text(tick, fontSize = 10.sp, color = SikiTokens.InkFaded)
                    }
                }
            }
        }

        // Section 4: Collapsible 고급 설정 (Server connection & Battery protection)
        Surface(
            shape = RoundedCornerShape(16.dp),
            color = SikiTokens.Surface,
            border = BorderStroke(1.dp, SikiTokens.Border),
            shadowElevation = 1.dp,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Column(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { advancedExpanded = !advancedExpanded }
                        .padding(horizontal = 15.dp, vertical = 13.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(9.dp),
                    ) {
                        Surface(
                            shape = RoundedCornerShape(9.dp),
                            color = SikiTokens.SurfaceSubtle,
                            modifier = Modifier.size(30.dp),
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                SikiShieldIcon(color = SikiTokens.InkSecondary, size = 15.dp)
                            }
                        }
                        Column(verticalArrangement = Arrangement.spacedBy(1.dp)) {
                            Text("고급 설정", style = MaterialTheme.typography.titleSmall)
                            Text(
                                text = "서버 연결 · 배터리 보호",
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Surface(
                            shape = RoundedCornerShape(999.dp),
                            color = SikiTokens.SurfaceSubtle,
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 7.dp, vertical = 5.dp),
                                horizontalArrangement = Arrangement.spacedBy(5.dp),
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(6.5.dp)
                                        .clip(CircleShape)
                                        .background(if (isConnected) SikiTokens.Sage else SikiTokens.Warning),
                                )
                                Box(
                                    modifier = Modifier
                                        .size(6.5.dp)
                                        .clip(CircleShape)
                                        .background(if (batteryExempt) SikiTokens.Sage else SikiTokens.Warning),
                                )
                            }
                        }
                        SikiChevronIcon(
                            expanded = advancedExpanded,
                            color = SikiTokens.InkMuted,
                            size = 16.dp,
                        )
                    }
                }

                // Always-visible 1-tap QR pairing strip (connects to Mac Siki.app in 3 seconds)
                Surface(
                    onClick = onOpenQrScanner,
                    shape = RoundedCornerShape(10.dp),
                    color = SikiTokens.AccentSoft,
                    border = BorderStroke(1.dp, SikiTokens.AccentHalo),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 15.dp, end = 15.dp, bottom = 8.dp),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            SikiQrIcon(color = SikiTokens.Accent, size = 16.dp)
                            Text(
                                text = "QR 코드로 PC 연결",
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = SikiTokens.Accent,
                            )
                        }
                        Text(
                            text = "스캔하기 →",
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = SikiTokens.Accent,
                        )
                    }
                }

                // Compact always-visible protection status strip
                Surface(
                    shape = RoundedCornerShape(10.dp),
                    color = SikiTokens.Canvas,
                    border = BorderStroke(1.dp, SikiTokens.Border),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 15.dp),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 11.dp, vertical = 8.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .clip(CircleShape)
                                    .background(if (batteryExempt) SikiTokens.Sage else SikiTokens.Warning),
                            )
                            Text(
                                text = if (batteryExempt) "백그라운드 유지 · 보호됨" else "백그라운드 유지 · 확인 필요",
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Medium,
                                color = if (batteryExempt) SikiTokens.Sage else SikiTokens.Warning,
                            )
                        }
                        if (!batteryExempt) {
                            Text(
                                text = "설정 열기",
                                fontSize = 11.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = SikiTokens.Ink,
                                modifier = Modifier
                                    .clip(RoundedCornerShape(6.dp))
                                    .clickable { onRequestBatteryExemption() }
                                    .padding(horizontal = 4.dp, vertical = 2.dp),
                            )
                        } else {
                            Text(
                                text = if (isConnected) "연결 정상" else "오프라인",
                                fontSize = 11.sp,
                                color = SikiTokens.InkMuted,
                            )
                        }
                    }
                }

                AnimatedVisibility(visible = advancedExpanded) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 15.dp, end = 15.dp, top = 10.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        // Quick server presets
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                onClick = { onSaveConnection(ServerConfigStore.DEFAULT_SERVER_URL, apiKey) },
                                shape = RoundedCornerShape(999.dp),
                                border = BorderStroke(1.dp, SikiTokens.BorderStrong),
                            ) {
                                Text("외출/5G (Tailscale)", fontSize = 12.sp, color = SikiTokens.Ink)
                            }
                            if (lanUrl.isNotBlank() && lanUrl != serverUrl) {
                                OutlinedButton(
                                    onClick = { onSaveConnection(lanUrl, apiKey) },
                                    shape = RoundedCornerShape(999.dp),
                                    border = BorderStroke(1.dp, SikiTokens.BorderStrong),
                                ) {
                                    Text("집 Wi-Fi", fontSize = 12.sp, color = SikiTokens.Ink)
                                }
                            }
                        }

                        OutlinedTextField(
                            value = serverUrl,
                            onValueChange = onServerUrlChange,
                            label = { Text("서버 주소") },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            shape = RoundedCornerShape(10.dp),
                        )
                        OutlinedTextField(
                            value = apiKey,
                            onValueChange = onApiKeyChange,
                            label = { Text("API Key") },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            shape = RoundedCornerShape(10.dp),
                        )
                    }
                }

                Button(
                    onClick = { onSaveConnection(serverUrl, apiKey) },
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = SikiTokens.Ink,
                        contentColor = Color.White,
                    ),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 15.dp, vertical = 12.dp),
                    contentPadding = PaddingValues(vertical = 11.dp),
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        SikiCheckIcon(color = Color.White, size = 14.dp)
                        Text("저장 및 연결 확인", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = Color.White)
                    }
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))
    }
}

@Composable
private fun VoiceprintMiniWaveform(enrolled: Boolean) {
    val heights = remember { floatArrayOf(0.28f, 0.55f, 0.38f, 0.86f, 0.64f, 1.0f, 0.52f, 0.78f, 0.42f, 0.66f, 0.30f) }
    Canvas(modifier = Modifier.width(56.dp).height(18.dp)) {
        val count = heights.size
        val step = size.width / count
        val barW = step * 0.48f
        val barColor = if (enrolled) SikiTokens.Sage else SikiTokens.BorderStrong
        heights.forEachIndexed { idx, frac ->
            val h = size.height * frac
            drawRoundRect(
                color = barColor.copy(alpha = if (idx % 2 == 0) 0.55f else 0.95f),
                topLeft = Offset(idx * step + (step - barW) / 2f, (size.height - h) / 2f),
                size = Size(barW, h),
                cornerRadius = CornerRadius(barW / 2f, barW / 2f),
            )
        }
    }
}

// ============================================================================
// BOTTOM NAVIGATION BAR (3 TABS — Acoustic Paper Pill Highlight)
// ============================================================================
@Composable
private fun SikiBottomNavBar(
    activeTab: SikiTab,
    onSelect: (SikiTab) -> Unit,
) {
    Surface(
        color = SikiTokens.Surface,
        shadowElevation = 4.dp,
    ) {
        Column(modifier = Modifier.navigationBarsPadding()) {
            HorizontalDivider(color = SikiTokens.Border, thickness = 1.dp)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(64.dp)
                    .padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                for (tab in SikiTab.entries) {
                    val selected = tab == activeTab
                    val tint = when {
                        selected && tab == SikiTab.RECORD -> SikiTokens.Accent
                        selected -> SikiTokens.Ink
                        else -> SikiTokens.InkMuted
                    }
                    val pillBg = when {
                        selected && tab == SikiTab.RECORD -> SikiTokens.AccentSoft
                        selected -> SikiTokens.SurfaceSubtle
                        else -> Color.Transparent
                    }
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .clip(RoundedCornerShape(12.dp))
                            .clickable { onSelect(tab) }
                            .padding(vertical = 6.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(3.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(999.dp))
                                .background(pillBg)
                                .padding(horizontal = 14.dp, vertical = 4.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            when (tab) {
                                SikiTab.RECORD -> SikiMicIcon(color = tint, size = 19.dp)
                                SikiTab.RECORDS -> SikiTranscriptsIcon(color = tint, size = 19.dp)
                                SikiTab.SETTINGS -> SikiSettingsIcon(color = tint, size = 19.dp)
                            }
                        }
                        Text(
                            text = tab.label,
                            fontSize = 11.sp,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            color = tint,
                        )
                    }
                }
            }
        }
    }
}
