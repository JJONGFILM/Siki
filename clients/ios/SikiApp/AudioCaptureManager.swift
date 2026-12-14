import AVFoundation
import Combine
import Foundation
import SikiCore

@MainActor
final class SikiAppModel: ObservableObject {
    @Published var config: SikiClientConfig
    @Published var isConnected: Bool = false
    @Published var connectionLabel: String = "연결 중"
    @Published var isRunning: Bool = false
    @Published var isPaused: Bool = false
    @Published var isSpeaking: Bool = false
    @Published var isYieldedForCall: Bool = false
    @Published var speechProbability: Float = 0
    @Published var capturedCount: Int = 0
    @Published var pendingWalCount: Int = 0

    @Published var transcripts: [TranscriptCardItem] = []
    @Published var speechMemory: SpeechMemorySnapshot?
    @Published var playingChunkId: String?
    @Published var loadingAudioChunkId: String?
    @Published var retranscribingId: String?
    @Published var enrolling: Bool = false
    @Published var enrollSeconds: Int = 0
    @Published var toastMessage: String?

    private let configStore = SikiClientConfigStore()
    private lazy var apiClient = SikiApiClient(configProvider: { [weak self] in
        self?.config ?? SikiClientConfig()
    })

    private var uploadQueue: OfflineUploadQueue?
    private let audioEngine = AVAudioEngine()
    private let segmenter = SpeechSegmenter()
    private var sessionId = "ios_\(UUID().uuidString.prefix(10))"
    private var audioPlayer: AVAudioPlayer?
    private var interruptionObserver: NSObjectProtocol?
    private var uploadTask: Task<Void, Never>?

    init() {
        let initial = configStore.load()
        self.config = initial
        self.segmenter.threshold = initial.vadThreshold

        let walDir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Siki/wal_queue", isDirectory: true)
        self.uploadQueue = try? OfflineUploadQueue(directory: walDir)
        self.pendingWalCount = uploadQueue?.pendingItems().count ?? 0

        setupAudioInterruptionHandling()
    }

    var isActiveListening: Bool {
        isRunning && !isPaused && !isYieldedForCall
    }

    func showToast(_ message: String) {
        toastMessage = message
        Task {
            try? await Task.sleep(nanoseconds: 2_600_000_000)
            if toastMessage == message { toastMessage = nil }
        }
    }

    func syncDashboard() async {
        do {
            let ok = try await apiClient.checkHealth()
            isConnected = ok
            connectionLabel = ok ? "연결됨" : "오프라인"
            if ok {
                async let tr = apiClient.fetchRecentTranscripts(limit: 25)
                async let mem = apiClient.fetchSpeechMemory(limit: 20)
                transcripts = (try? await tr) ?? transcripts
                if let memory = try? await mem {
                    speechMemory = memory
                    if memory.selfVoiceEnrolled && !config.selfVoiceEnrolled {
                        config.selfVoiceEnrolled = true
                        configStore.save(config)
                    }
                }
                drainUploadQueue()
            }
        } catch {
            isConnected = false
            connectionLabel = "오프라인"
        }
    }

    func applyPairing(_ payload: SikiPairingPayload) async {
        config.serverUrl = payload.serverUrl
        config.lanUrl = payload.lanUrl
        if !payload.apiKey.isEmpty {
            config.apiKey = payload.apiKey
        }
        configStore.save(config)
        await syncDashboard()
        showToast("PC Siki 서버와 연결됐어요!")
    }

    func saveConnection(serverUrl: String, apiKey: String) async {
        config.serverUrl = serverUrl
        config.apiKey = apiKey
        configStore.save(config)
        await syncDashboard()
        showToast("서버 연결 설정을 저장했어요.")
    }

    func updateThreshold(_ next: Float) {
        config.vadThreshold = next
        segmenter.threshold = next
        configStore.save(config)
    }

    func updateMicMode(directional: Bool) {
        config.micDirectional = directional
        configStore.save(config)
        showToast(directional ? "내 목소리 집중 모드로 바꿨어요." : "주변까지 함께 듣는 모드로 바꿨어요.")
        if isRunning && !isPaused {
            restartAudioEngine()
        }
    }

    func togglePrimaryOrb() {
        if !isRunning {
            Task { await startCapture() }
        } else if isPaused {
            isPaused = false
            restartAudioEngine()
        } else {
            isPaused = true
            stopAudioEngine(flush: true)
        }
    }

    func startCapture() async {
        let granted = await requestMicPermission()
        guard granted else {
            showToast("설정에서 마이크 권한을 허용해 주세요.")
            return
        }
        sessionId = "ios_\(UUID().uuidString.prefix(10))"
        isRunning = true
        isPaused = false
        restartAudioEngine()
    }

    private func requestMicPermission() async -> Bool {
        if #available(iOS 17.0, *) {
            return await AVAudioApplication.requestRecordPermission()
        } else {
            return await withCheckedContinuation { cont in
                AVAudioSession.sharedInstance().requestRecordPermission { ok in
                    cont.resume(returning: ok)
                }
            }
        }
    }

    private func restartAudioEngine() {
        stopAudioEngine(flush: false)
        do {
            let session = AVAudioSession.sharedInstance()
            let mode: AVAudioSession.Mode = config.micDirectional ? .voiceChat : .measurement
            try session.setCategory(
                .playAndRecord,
                mode: mode,
                options: [.allowBluetooth, .defaultToSpeaker, .mixWithOthers]
            )
            try session.setActive(true)

            let input = audioEngine.inputNode
            let inputFormat = input.outputFormat(forBus: 0)
            guard let targetFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false),
                  let converter = AVAudioConverter(from: inputFormat, to: targetFormat) else {
                showToast("오디오 포맷 초기화에 실패했어요.")
                return
            }

            input.removeTap(onBus: 0)
            input.installTap(onBus: 0, bufferSize: 2048, format: inputFormat) { [weak self] buffer, _ in
                guard let self else { return }
                let ratio = 16000.0 / max(1.0, inputFormat.sampleRate)
                let outFrames = AVAudioFrameCount(max(1, Int(Double(buffer.frameLength) * ratio)))
                guard let outBuf = AVAudioPCMBuffer(pcmFormat: targetFormat, frameCapacity: outFrames) else { return }

                var error: NSError?
                var supplied = false
                converter.convert(to: outBuf, error: &error) { _, outStatus in
                    if supplied {
                        outStatus.pointee = .noDataNow
                        return nil
                    }
                    supplied = true
                    outStatus.pointee = .haveData
                    return buffer
                }
                guard error == nil, let ch = outBuf.floatChannelData?[0] else { return }
                let samples = Array(UnsafeBufferPointer(start: ch, count: Int(outBuf.frameLength)))
                Task { @MainActor [weak self] in
                    self?.handleCapturedSamples(samples)
                }
            }

            audioEngine.prepare()
            try audioEngine.start()
        } catch {
            isRunning = false
            showToast("녹음 시작 실패: \(error.localizedDescription)")
        }
    }

    private func stopAudioEngine(flush: Bool) {
        audioEngine.inputNode.removeTap(onBus: 0)
        if audioEngine.isRunning {
            audioEngine.stop()
        }
        isSpeaking = false
        speechProbability = 0
        if flush, let chunk = segmenter.flush() {
            persistAndUpload(chunk)
        } else {
            segmenter.reset()
        }
    }

    private func handleCapturedSamples(_ samples: [Float]) {
        guard isActiveListening else { return }
        let res = segmenter.process(floatSamples: samples)
        speechProbability = res.probability
        isSpeaking = res.isSpeaking
        if let completed = res.completed {
            persistAndUpload(completed)
        }
    }

    private func persistAndUpload(_ chunk: SikiSpeechChunk) {
        guard let queue = uploadQueue else { return }
        let wav = chunk.encodeWav()
        if (try? queue.enqueue(
            wavData: wav,
            sessionId: sessionId,
            startedAt: chunk.startedAt,
            endedAt: chunk.endedAt,
            durationSeconds: chunk.durationSeconds
        )) != nil {
            capturedCount += 1
            pendingWalCount = queue.pendingItems().count
            drainUploadQueue()
        }
    }

    func drainUploadQueue() {
        guard uploadTask == nil, let queue = uploadQueue else { return }
        uploadTask = Task { [weak self] in
            defer { self?.uploadTask = nil }
            guard let self else { return }
            for item in queue.pendingItems() {
                let url = queue.audioURL(for: item)
                guard let data = try? Data(contentsOf: url) else {
                    try? queue.markUploaded(clientChunkId: item.clientChunkId)
                    continue
                }
                do {
                    try await apiClient.uploadChunk(item: item, audioData: data)
                    try? queue.markUploaded(clientChunkId: item.clientChunkId)
                    pendingWalCount = queue.pendingItems().count
                } catch {
                    break
                }
            }
            if queue.pendingItems().isEmpty {
                await syncDashboard()
            }
        }
    }

    func togglePlayback(chunkId: String) async {
        if playingChunkId == chunkId {
            audioPlayer?.stop()
            audioPlayer = nil
            playingChunkId = nil
            return
        }
        loadingAudioChunkId = chunkId
        defer { loadingAudioChunkId = nil }
        do {
            let data = try await apiClient.downloadChunkAudio(chunkId: chunkId)
            audioPlayer?.stop()
            let player = try AVAudioPlayer(data: data)
            player.play()
            audioPlayer = player
            playingChunkId = chunkId
        } catch {
            showToast("재생 실패: \(error.localizedDescription)")
        }
    }

    func saveCorrection(item: TranscriptCardItem, editedText: String) async {
        do {
            try await apiClient.calibrateTranscript(
                transcriptId: item.transcriptId,
                correctedText: editedText,
                isSelfConfirmed: nil
            )
            showToast("고친 단어를 기억해 뒀어요!")
            await syncDashboard()
        } catch {
            showToast("저장에 실패했어요: \(error.localizedDescription)")
        }
    }

    func toggleSelfSpeaker(item: TranscriptCardItem, markAsSelf: Bool) async {
        do {
            try await apiClient.calibrateTranscript(
                transcriptId: item.transcriptId,
                correctedText: item.fullText,
                isSelfConfirmed: markAsSelf
            )
            showToast(markAsSelf ? "내 목소리로 표시하고 성문에 반영했어요." : "주변 사람으로 바꾸고 기억해 뒀어요.")
            await syncDashboard()
        } catch {
            showToast("화자 변경 실패: \(error.localizedDescription)")
        }
    }

    func retranscribe(item: TranscriptCardItem) async {
        retranscribingId = item.transcriptId
        defer { retranscribingId = nil }
        do {
            try await apiClient.retranscribeTranscript(transcriptId: item.transcriptId)
            showToast("기억해 둔 단어를 반영해 다시 받아썼어요!")
            await syncDashboard()
        } catch {
            showToast("다시 받아쓰기 실패: \(error.localizedDescription)")
        }
    }

    func startSelfVoiceEnrollment() async {
        let granted = await requestMicPermission()
        guard granted else {
            showToast("마이크 권한을 허용해 주세요.")
            return
        }
        let wasRunning = isRunning && !isPaused
        if wasRunning { stopAudioEngine(flush: false) }

        enrolling = true
        enrollSeconds = 0
        defer {
            enrolling = false
            if wasRunning { restartAudioEngine() }
        }

        let tempUrl = FileManager.default.temporaryDirectory.appendingPathComponent("siki_enroll.wav")
        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatLinearPCM,
            AVSampleRateKey: 16000,
            AVNumberOfChannelsKey: 1,
            AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsFloatKey: false,
        ]
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.playAndRecord, mode: .voiceChat, options: [.defaultToSpeaker])
            try session.setActive(true)
            let recorder = try AVAudioRecorder(url: tempUrl, settings: settings)
            recorder.record()
            for sec in 1...30 {
                try await Task.sleep(nanoseconds: 1_000_000_000)
                enrollSeconds = sec
            }
            recorder.stop()
            let wavData = try Data(contentsOf: tempUrl)
            try? FileManager.default.removeItem(at: tempUrl)
            try await apiClient.enrollSelfVoice(wavData: wavData)
            config.selfVoiceEnrolled = true
            configStore.save(config)
            showToast("내 목소리 등록을 완료했어요!")
            await syncDashboard()
        } catch {
            showToast("목소리 등록 실패: \(error.localizedDescription)")
        }
    }

    private func setupAudioInterruptionHandling() {
        interruptionObserver = NotificationCenter.default.addObserver(
            forName: AVAudioSession.interruptionNotification,
            object: nil,
            queue: .main
        ) { [weak self] note in
            guard let self,
                  let info = note.userInfo,
                  let typeVal = info[AVAudioSessionInterruptionTypeKey] as? UInt,
                  let type = AVAudioSession.InterruptionType(rawValue: typeVal) else { return }
            Task { @MainActor in
                switch type {
                case .began:
                    if self.isRunning && !self.isPaused {
                        self.isYieldedForCall = true
                        self.stopAudioEngine(flush: true)
                    }
                case .ended:
                    if self.isYieldedForCall {
                        self.isYieldedForCall = false
                        if self.isRunning && !self.isPaused {
                            self.restartAudioEngine()
                        }
                    }
                @unknown default:
                    break
                }
            }
        }
    }
}
